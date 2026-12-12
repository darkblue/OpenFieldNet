"""One local acquisition with monotonic deadlines. No device command or network endpoints."""

import json
import logging
import math
import os
import resource
import signal
import sqlite3
import sys
import time
from datetime import UTC, datetime
from hashlib import sha256
from pathlib import Path
from threading import Event
from uuid import UUID, uuid5

from .clock import observe
from .diagnostic_probe import DiagnosticProbe
from .hardware import LinuxProvider, resources
from .journal import Journal

LOG = logging.getLogger(__name__)


def build_info() -> dict:
    receipt = Path(sys.prefix) / "openfieldnet-build.json"
    if not receipt.exists():
        return {"build_id": None, "git_commit": None}
    pkg = json.loads(receipt.read_bytes())["package"]
    return {
        key: pkg.get(key)
        for key in ("build_id", "git_commit", "version", "architecture", "manifest_sha256")
    }


def publish(folder: Path, name: str, data: dict):
    temporary = folder / (name + ".pending")
    with temporary.open("x") as output:
        json.dump(data, output, allow_nan=False)
        output.flush()
    temporary.replace(folder / name)


class Volumes:
    """Write committed sample bytes independently of journal maintenance and annotation order."""

    def __init__(self, folder: Path, identity: dict, limit: int):
        self.folder = folder
        self.identity = identity
        self.limit = limit
        self.parts: list[dict] = []
        self.part: dict = {}

    def append(self, store: Journal, sample_id: str):
        (payload,) = store.db.execute(
            "SELECT payload FROM events WHERE id=?", (sample_id,)
        ).fetchone()
        data = payload.encode()
        item = json.loads(data)
        if not self.part:
            index = len(self.parts)
            self.part = {
                **self.identity,
                "index": index,
                "segment_id": str(uuid5(UUID(self.identity["session"]), str(index))),
                "file": f"samples-{index:04d}.jsonl",
                "start": item["utc"],
                "first_slot": sum(p["expected"] for p in self.parts),
                "actual": 0,
                "errors": 0,
            }
            self.hash = sha256()
            self.handle = (self.folder / self.part["file"]).open("xb")
        self.handle.write(data)
        self.handle.flush()
        self.hash.update(data)
        self.part["actual"] += 1
        self.part["errors"] += int(bool(item.get("error")))
        self.part.update(end=item["utc"], last_slot=item["slot"])
        if self.part["actual"] >= self.limit:
            self.finish(False)

    def finish(self, interrupted: bool):
        if self.part:
            with self.handle:
                self.handle.flush()
                os.fsync(self.handle.fileno())
            p = self.part
            expected = p["last_slot"] - p["first_slot"] + 1
            p.update(
                expected=expected,
                missed=expected - p["actual"],
                sha256=self.hash.hexdigest(),
                interrupted=interrupted,
                integrity="SEALED",
            )
            self.parts.append(p)
            self.part = {}
            publish(
                self.folder,
                "segments.json",
                {"schema": 1, "segments": self.parts, "complete": False},
            )


def run(
    folder: Path,
    store: Journal,
    seconds: int,
    interval: float,
    method: str,
    serial: Path | None,
    limit: int,
):
    from .recorder import LIMIT, RESERVE, add

    planned = math.ceil(seconds / interval)
    if not 1 <= limit <= 20000 or math.ceil(planned / limit) > 512:
        raise ValueError("segment budget exceeded")
    meta = json.loads((folder / "experiment.json").read_bytes())
    boot = str(UUID(Path("/proc/sys/kernel/random/boot_id").read_text().strip()))
    identity = {**meta, "boot_session": boot, "build": build_info()}
    parts = Volumes(folder, identity, limit)
    stop = Event()
    original = {}
    provider = LinuxProvider(serial)
    provider.start()
    marker = folder / "recording"
    marker.touch(exist_ok=False)
    probe = DiagnosticProbe(
        "recorder-clock",
        lambda: {"state": "AVAILABLE", "value": observe(meta["device"], boot, method)},
        interval=60,
        deadline=2.5,
        log=LOG,
    )
    totals = {
        "planned": planned,
        "actual": 0,
        "missed": 0,
        "errors": 0,
        "queue_depth": 0,
        "interval_s": interval,
        "serial_bytes": 0,
        "poll_limit_hits": 0,
    }
    status = {"state": "RECORDING", "source": "LINUX_READ_ONLY", **identity}
    raw = None
    reason = "COMPLETED"
    try:
        for sig in (signal.SIGINT, signal.SIGTERM):
            original[sig] = signal.signal(sig, lambda *_: stop.set())
        add(
            store,
            "start",
            boot_session=boot,
            method=method,
            interval=interval,
            planned=planned,
            segment_samples=limit,
            build=identity["build"],
        )
        raw = (folder / "nmea.txt").open("xb") if serial else None
        probe.thread.start()
        if method == "local":
            probe.first.wait(0.05)
        observed = None
        previous = time.process_time()
        start = last = time.monotonic()
        due = 0
        while due < planned:
            now = time.monotonic()
            if stop.is_set() or (folder / "stop").exists():
                reason = "STOPPED"
                break
            if now >= start + seconds:
                break
            if now < start + due * interval:
                stop.wait(min(0.2, start + due * interval - now))
                continue
            slot = min(planned - 1, int((now - start) / interval))
            if slot < due:
                continue
            system = resources(folder)
            if (
                system["disk_free_bytes"] < RESERVE
                or sum(p.stat().st_size for p in folder.iterdir()) > LIMIT
            ):
                reason = "LOW_DISK"
                add(store, "storage_limit")
                break
            try:
                snapshot = provider.sample()
                serial_data = snapshot["serial_input"]
                chunk = bytes.fromhex(serial_data.get("data_hex", ""))
                sample = {
                    "serial_state": serial_data["state"],
                    "camera_state": snapshot["camera"]["state"],
                    "temperature": snapshot["temperature_c"]["value"],
                    "network": [
                        {
                            k: row[k]
                            for k in ("name", "operstate", "carrier", "rx_bytes", "tx_bytes")
                        }
                        for row in snapshot["network"]["value"][:32]
                    ],
                }
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                chunk = b""
                sample = {
                    "error": type(exc).__name__,
                    "temperature": [],
                    "network": [],
                    "serial_state": "UNKNOWN",
                    "camera_state": "UNKNOWN",
                }
                totals["errors"] += 1
            if raw and chunk:
                raw.write(chunk)
                raw.flush()
                totals["serial_bytes"] += len(chunk)
                totals["poll_limit_hits"] += int(len(chunk) == 4096)
            cpu = time.process_time()
            diagnostic = probe.view()
            clock = diagnostic.get("value")
            fresh = clock if diagnostic.get("observed_at") != observed else None
            observed = diagnostic.get("observed_at")
            sample.update(
                slot=slot,
                missed_before=slot - due,
                lateness_s=now - (start + slot * interval),
                clock=fresh,
                clock_probe=diagnostic.get("diagnostic_event", diagnostic["state"]),
                disk_free_bytes=system["disk_free_bytes"],
                peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                cpu_pct=100 * (cpu - previous) / (now - last)
                if last > start and now > last
                else None,
                read_s=time.monotonic() - now,
            )
            sid = add(store, "sample", **sample)
            totals["actual"] += 1
            totals["missed"] += slot - due
            due = slot + 1
            parts.append(store, sid)
            status.update(
                {
                    **sample,
                    "clock": clock,
                    "at": datetime.now(UTC).isoformat(),
                    "sample_s": time.monotonic() - now,
                }
            )
            publish(folder, "status.json", status | totals)
            previous, last = cpu, now
        remaining = start + seconds - time.monotonic()
        if reason == "COMPLETED" and remaining > 0:
            while remaining > 0:
                if stop.wait(min(0.2, remaining)) or (folder / "stop").exists():
                    reason = "STOPPED"
                    break
                remaining = start + seconds - time.monotonic()
        parts.finish(reason == "LOW_DISK")
        totals["missed"] = planned - totals["actual"]
        add(store, "stop", reason=reason, **totals)
        publish(
            folder,
            "segments.json",
            {
                "schema": 1,
                "segments": parts.parts,
                "complete": reason == "COMPLETED" and not totals["missed"] and not totals["errors"],
                "reason": reason,
                **totals,
            },
        )
        publish(
            folder,
            "status.json",
            status | totals | {"state": reason, "at": datetime.now(UTC).isoformat()},
        )
        marker.unlink()
    except (sqlite3.Error, OSError, ValueError, RuntimeError) as exc:
        try:
            publish(
                folder,
                "status.json",
                status
                | totals
                | {
                    "state": "FAILED",
                    "reason": type(exc).__name__,
                    "at": datetime.now(UTC).isoformat(),
                },
            )
        except OSError:
            LOG.exception("recorder status unavailable")
        raise
    finally:
        if parts.part and hasattr(parts, "handle"):
            parts.handle.close()
        if raw:
            raw.close()
        provider.close()
        probe.finish(0.1)
        for sig, handler in original.items():
            signal.signal(sig, handler)
