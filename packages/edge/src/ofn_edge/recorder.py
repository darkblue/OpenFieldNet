"""Isolated per-experiment read-only evidence ledger. No network or actuation calls."""

import fcntl
import json
import os
import re
import shutil
import struct
import time
import zipfile
from contextlib import contextmanager
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from uuid import UUID, uuid4

from .journal import Journal

FILES = {
    "nmea.txt",
    "flight.bin",
    "flight.ulg",
    "flight.tlog",
    "camera.webm",
    "camera.mp4",
    "bench.json",
    "gnss-reference.json",
    "segments.json",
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
    identifier = str(uuid4())
    if not store.append(
        "events",
        identifier,
        encode(
            {"kind": kind, "utc": datetime.now(UTC).isoformat(), "mono": time.monotonic(), **fields}
        ).decode(),
    ):
        raise ValueError("journal full")
    return identifier


def attach(folder: Path, name: str, source: Path):
    if (
        name not in FILES - {"events.jsonl", "experiment.json", "segments.json"}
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


def record(
    folder: Path,
    seconds: int,
    interval: float,
    method: str,
    serial: Path | None = None,
    segment_samples: int = 5000,
):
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
        from .capture import run

        run(folder, store, seconds, interval, method, serial, segment_samples)


def check_parts(folder: Path):
    index = folder / "segments.json"
    if not index.exists():
        return
    if index.stat().st_size > 2 * 1024**2:
        raise ValueError("segment index too large")
    for i, item in enumerate(json.loads(index.read_bytes())["segments"]):
        name = f"samples-{i:04d}.jsonl"
        path = folder / name
        if item["file"] != name or path.is_symlink() or digest(path) != item["sha256"]:
            raise ValueError("segment digest mismatch")


def seal(folder: Path):
    with exclusive(folder) as store, (folder / "journal.sqlite").open("rb") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if any(p.name.endswith(".partial") for p in folder.iterdir()):
            raise ValueError("incomplete attachment")
        check_parts(folder)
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


def inspect(folder: Path) -> dict:
    """Reconcile segment hashes against raw journal export, even after transferring the ZIP."""
    files = verify(folder)
    meta = json.loads((folder / "experiment.json").read_bytes())
    index: dict = {}
    if "segments.json" in files:
        if (folder / "segments.json").stat().st_size > 2 * 1024**2:
            raise ValueError("oversize index")
        index = json.loads((folder / "segments.json").read_bytes())
    parts = index.get("segments", [])
    pos = actual = errors = count = clock_count = 0
    checksum = sha256()
    start: dict = {}
    end: dict = {}
    last_clock = None
    unclean = False
    last_slot = -1
    with (folder / "events.jsonl").open("rb") as stream:
        while line := stream.readline(65537):
            if len(line) > 65536:
                raise ValueError("oversize event")
            event = json.loads(line)
            kind = event["kind"]
            if kind == "start":
                start = event
            elif kind == "stop":
                end = event
            elif kind == "unclean_exit":
                unclean = True
            elif kind == "sample":
                if event.get("clock"):
                    clock_count += 1
                    last_clock = event["clock"]
                if "slot" in event:
                    if event["slot"] <= last_slot:
                        raise ValueError("slot regression")
                    last_slot = event["slot"]
                actual += 1
                errors += int(bool(event.get("error")))
                checksum.update(line)
                count += 1
                if pos < len(parts) and count == parts[pos]["actual"]:
                    p = parts[pos]
                    if (
                        checksum.hexdigest() != p["sha256"]
                        or p["index"] != pos
                        or any(p[k] != meta[k] for k in ("experiment", "session", "device"))
                        or p["boot_session"] != start["boot_session"]
                        or p["build"] != start.get("build")
                    ):
                        raise ValueError("segment mismatch")
                    pos += 1
                    count = 0
                    checksum = sha256()
    planned = start.get("planned")
    passed = bool(
        parts
        and start
        and end
        and not unclean
        and index.get("complete")
        and not errors
        and pos == len(parts)
        and not count
        and actual == planned == end.get("actual") == index.get("actual")
        and last_slot == actual - 1
        and end.get("reason") == "COMPLETED"
    )
    return {
        "kind": "capture",
        "experiment": meta["experiment"],
        "device": meta["device"],
        "session": meta["session"],
        "build": start.get("build"),
        "boot_session": start.get("boot_session"),
        "files": files,
        "segments": pos,
        "actual": actual,
        "planned": planned,
        "errors": errors,
        "missed": planned - actual if planned is not None else None,
        "clock_count": clock_count,
        "clock": last_clock,
        "unclean_exit": unclean,
        "unsealed_samples": count,
        "status": "PASS" if passed else "FAIL" if unclean or errors else "PARTIAL",
        "scope": "RECORDER_INTEGRITY_ONLY",
    }
