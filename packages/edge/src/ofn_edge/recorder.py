"""Isolated per-experiment read-only evidence ledger. No network or actuation calls."""

import fcntl
import json
import os
import re
import resource
import shutil
import signal
import struct
import time
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Event
from uuid import UUID, uuid4

from .clock import observe
from .hardware import LinuxProvider, resources
from .journal import Journal

FILES = {
    "nmea.txt",
    "flight.bin",
    "flight.ulg",
    "flight.tlog",
    "camera.webm",
    "camera.mp4",
    "bench.json",
    "events.jsonl",
    "experiment.json",
}
LIMIT = 2 * 1024**3
RESERVE = 64 * 1024**2
QUOTAS = {"events": 300000}


def encode(data) -> bytes:
    return (json.dumps(data, sort_keys=True, allow_nan=False) + "\n").encode()


def create(folder: Path, experiment: UUID, device: str):
    if experiment.int == 0 or not re.fullmatch("[a-zA-Z0-9][a-zA-Z0-9_.-]{0,46}", device):
        raise ValueError("invalid experiment or device")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    with (folder / "experiment.json").open("xb") as out:
        out.write(
            encode(
                {
                    "schema_version": 1,
                    "experiment": str(experiment),
                    "device": device,
                    "session": str(uuid4()),
                    "created_at": datetime.now(UTC).isoformat(),
                }
            )
        )
    Journal(folder / "journal.sqlite", QUOTAS).close()


@contextmanager
def exclusive(folder: Path):
    if (
        folder.is_symlink()
        or not (folder / "journal.sqlite").is_file()
        or any(p.is_symlink() for p in folder.iterdir())
    ):
        raise ValueError("unsafe or missing experiment")
    with (folder / "lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if (folder / "manifest.json").exists():
            raise ValueError("sealed experiment")
        store = Journal(folder / "journal.sqlite", QUOTAS)
        try:
            if not store.check():
                raise ValueError("journal integrity failure")
            yield store
        finally:
            store.close()


def add(store: Journal, kind: str, **fields):
    if not store.append(
        "events",
        uuid4(),
        encode(
            {"kind": kind, "utc": datetime.now(UTC).isoformat(), "mono": time.monotonic(), **fields}
        ).decode(),
    ):
        raise ValueError("journal full")


def attach(folder: Path, name: str, source: Path):
    if (
        name not in FILES - {"events.jsonl", "experiment.json"}
        or not source.is_file()
        or source.is_symlink()
    ):
        raise ValueError("unsupported input")
    with exclusive(folder) as store:
        size = source.stat().st_size
        if (
            size <= 0
            or size + sum(p.stat().st_size for p in folder.iterdir()) > LIMIT
            or shutil.disk_usage(folder).free < size + RESERVE
        ):
            raise ValueError("insufficient disk or file quota")
        partial = folder / (name + ".partial")
        if (folder / name).exists():
            raise FileExistsError(name)
        with source.open("rb") as inp, partial.open("xb") as out:
            remaining = size
            while remaining:
                chunk = inp.read(min(remaining, 1024**2))
                if not chunk:
                    raise ValueError("input shortened")
                out.write(chunk)
                remaining -= len(chunk)
            if inp.read(1):
                raise ValueError("input grew")
            out.flush()
            os.fsync(out.fileno())
        partial.rename(folder / name)
        add(store, "attachment", file=name, sha256=digest(folder / name))


def digest(path: Path) -> str:
    h = sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024**2), b""):
            h.update(chunk)
    return h.hexdigest()


def note(folder: Path, text: str):
    if not re.fullmatch(r"[\w .、，。-]{1,80}", text) or not text[0].isalnum():
        raise ValueError("public annotation required")
    with (folder / "journal.sqlite").open("rb") as handle:
        fcntl.flock(handle, fcntl.LOCK_SH)
        if (folder / "manifest.json").exists() or not (folder / "recording").is_file():
            raise ValueError("not recording")
        store = Journal(folder / "journal.sqlite", QUOTAS)
        try:
            add(store, "note", text=text)
        finally:
            store.close()


def record(folder: Path, seconds: int, interval: float, method: str, serial: Path | None = None):
    if not 1 <= seconds <= 259200 or not 0.1 <= interval <= 300 or seconds / interval > 290000:
        raise ValueError("invalid sampling budget")
    with exclusive(folder) as store:
        if (
            store.backlog()
            and store.db.execute(
                "SELECT 1 FROM events WHERE json_extract(payload,'$.kind')='start'"
            ).fetchone()
        ):
            raise ValueError("use a new acquisition directory")
        metadata = json.loads((folder / "experiment.json").read_bytes())
        boot = str(UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
        stop = Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        provider = LinuxProvider(serial)
        provider.start()
        started = last = time.monotonic()
        previous = time.process_time()
        marker = folder / "recording"
        marker.touch(exist_ok=False)
        add(store, "start", boot_session=boot, method=method, interval=interval)
        raw = (folder / "nmea.txt").open("xb") if serial else None
        try:
            clock_due = 0.0
            while (
                time.monotonic() - started < seconds
                and not stop.is_set()
                and not (folder / "stop").exists()
            ):
                system = resources(folder)
                if (
                    system["disk_free_bytes"] < RESERVE
                    or sum(p.stat().st_size for p in folder.iterdir()) > LIMIT
                ):
                    add(store, "storage_limit")
                    break
                snap = provider.sample()
                chunk = snap["serial_input"].pop("data_hex", None)
                if raw and chunk:
                    raw.write(bytes.fromhex(chunk))
                    raw.flush()
                now = time.monotonic()
                cpu = time.process_time()
                clock = None
                if now >= clock_due:
                    clock = observe(metadata["device"], boot, method)
                    clock_due = now + 60
                interfaces = [
                    {k: row[k] for k in ("name", "operstate", "carrier", "rx_bytes", "tx_bytes")}
                    for row in snap["network"]["value"][:32]
                ]
                add(
                    store,
                    "sample",
                    clock=clock,
                    temperature=snap["temperature_c"]["value"],
                    network=interfaces,
                    serial_state=snap["serial_input"]["state"],
                    camera_state=snap["camera"]["state"],
                    disk_free_bytes=system["disk_free_bytes"],
                    peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                    cpu_pct=100 * (cpu - previous) / (now - last)
                    if last > started and now > last
                    else None,
                )
                previous, last = cpu, now
                until = min(started + seconds, now + interval)
                while not stop.is_set() and not (folder / "stop").exists():
                    remaining = until - time.monotonic()
                    if remaining <= 0:
                        break
                    stop.wait(min(remaining, 0.25))
            add(store, "stop")
        finally:
            if raw:
                raw.close()
            provider.close()
        if marker.exists():
            marker.unlink()


def seal(folder: Path):
    with exclusive(folder) as store, (folder / "journal.sqlite").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if any(p.name.endswith(".partial") for p in folder.iterdir()):
            raise ValueError("incomplete attachment")
        if (folder / "recording").exists():
            add(store, "unclean_exit")
        events = folder / "events.jsonl"
        with events.open("xb") as out:
            for (payload,) in store.db.execute("SELECT payload FROM events ORDER BY rowid"):
                item = json.loads(payload)
                if item["kind"] == "attachment" and digest(folder / item["file"]) != item["sha256"]:
                    raise ValueError("attachment changed")
                out.write(payload.encode())
        data = {name: digest(folder / name) for name in sorted(FILES) if (folder / name).is_file()}
        if sum((folder / k).stat().st_size for k in data) > LIMIT:
            raise ValueError("evidence quota")
        with (folder / "manifest.json").open("xb") as f:
            f.write(encode(data))
        return data


def verify(folder: Path) -> dict:
    path = folder / "manifest.json"
    if path.is_symlink() or path.stat().st_size > 4096:
        raise ValueError("invalid manifest")
    files = json.loads(path.read_bytes())
    if (
        not isinstance(files, dict)
        or not {"experiment.json", "events.jsonl"} <= files.keys() <= FILES
    ):
        raise ValueError("invalid file list")
    if {k for k in FILES if (folder / k).exists()} != files.keys():
        raise ValueError("unregistered evidence")
    if any((folder / k).is_symlink() or not (folder / k).is_file() for k in files):
        raise ValueError("unsafe entry")
    if sum((folder / k).stat().st_size for k in files) > LIMIT:
        raise ValueError("quota exceeded")
    for name, value in files.items():
        if digest(folder / name) != value:
            raise ValueError("digest mismatch")
    return files


def bundle(folder: Path, output: Path):
    files = verify(folder)
    if (
        shutil.disk_usage(output.parent).free
        < sum((folder / k).stat().st_size for k in files) + RESERVE
    ):
        raise ValueError("low disk")
    with zipfile.ZipFile(output, "x", compression=zipfile.ZIP_STORED) as archive:
        for name in sorted([*files, "manifest.json"]):
            archive.write(folder / name, name)
    verify_zip(output)


def verify_zip(path: Path):
    if path.stat().st_size > LIMIT + 65536:
        raise ValueError("oversized archive")
    # This recorder writes small classic central directories without ZIP comments.
    # Bound metadata before ZipFile allocates a ZipInfo per entry.
    size = path.stat().st_size
    if size < 22 or path.is_symlink():
        raise ValueError("invalid archive")
    with path.open("rb") as fp:
        fp.seek(-22, os.SEEK_END)
        signature, disk, start, local, total, length, offset, comment = struct.unpack(
            "<4s4H2LH", fp.read(22)
        )
    if (
        signature != b"PK\x05\x06"
        or disk
        or start
        or comment
        or local != total
        or total > len(FILES) + 1
        or length > 4096
        or offset + length + 22 != size
    ):
        raise ValueError("unsupported central directory")
    with zipfile.ZipFile(path) as archive:
        names = archive.namelist()
        if (
            len(names) != len(set(names))
            or "manifest.json" not in names
            or not set(names) <= FILES | {"manifest.json"}
        ):
            raise ValueError("unexpected entries")
        if (
            any(
                f.compress_type != zipfile.ZIP_STORED or f.flag_bits & 1 for f in archive.infolist()
            )
            or archive.getinfo("manifest.json").file_size > 4096
        ):
            raise ValueError("not a recorder bundle")
        files = json.loads(archive.read("manifest.json"))
        if (
            not isinstance(files, dict)
            or not {"events.jsonl", "experiment.json"} <= files.keys()
            or set(names) != set(files) | {"manifest.json"}
        ):
            raise ValueError("incomplete bundle")
        for name, value in files.items():
            h = sha256()
            with archive.open(name) as f:
                for chunk in iter(lambda: f.read(1024**2), b""):
                    h.update(chunk)
            if h.hexdigest() != value:
                raise ValueError("digest mismatch")
        return files
