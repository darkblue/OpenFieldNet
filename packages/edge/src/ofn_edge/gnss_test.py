"""Passive board checks and deterministic isolated pseudo-terminal experiments."""

import csv
import gzip
import json
import os
import platform
import pty
import resource
import shutil
import signal
import sqlite3
import struct
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
from contextlib import closing
from itertools import groupby
from pathlib import Path
from uuid import uuid4

from . import acquisition as ac
from . import gnss_store as store
from .gnss_stream import SYNC, Stream, checksum
from .provenance import PROCESS


def line(body):
    xor = 0
    for x in body.encode():
        xor ^= x
    return f"${body}*{xor:02X}\r\n".encode()


def packet(mid, payload, cls=1):
    body = struct.pack("<BBH", cls, mid, len(payload)) + payload
    return SYNC + body + checksum(body)


def fixture(i):
    return packet(0x22, struct.pack("<IiiII", i, 0, 0, 100, 1)) + line(
        "GPGGA,123519,4807.038,N,01131.000,E,1,08,0.9,545.4,M,46.9,M,,"
    )


def software():
    s = Stream()
    data = fixture(1)
    frames = [v for x in data for v in s.feed(bytes([x]))]
    return {
        "result": "PASS"
        if [r[2] for r in frames] == ["NAV-CLOCK", "GGA"] and frames[1][4]["valid"]
        else "FAIL",
        "frames": len(frames),
    }


def child(root, device, baud, fmt=store.GNSS):
    if not device.startswith("/dev/pts/") or not ac.valid_path(device, True):
        raise ValueError("test PTY required")
    cfg: dict = {k: v[0] for k, v in ac.LIMITS.items()}
    cfg.update(
        root=root,
        node_id="pty",
        receiver={"id": "pty", "device": device, "baudrate": baud},
        config_digest=None,
        min_free_mib=1,
        segment_seconds=2,
        chrony=False,
        measure_latency=True,
        # The historic one-second regression still exercises its original settings.
        flush_interval_ms=1000 if os.environ.get("OFN_BENCH_BATCHED") == "1" else 450,
        commit_interval_ms=1000 if os.environ.get("OFN_BENCH_BATCHED") == "1" else 450,
        compact_index=os.environ.get("OFN_BENCH_COMPACT") == "1",
    )
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    ac.record(cfg, stop, test=True, fmt=fmt)


def replayed_frames(raw_parts, fmt):
    """Count recovered frames without inventing continuity across an unindexed tail."""
    records = (chunk for raw in raw_parts for chunk in store.chunks(raw))
    count = 0
    for _, generation in groupby(records, key=lambda chunk: chunk[4]):
        decoder = fmt.decoder()
        for _, _, _, mono, _, data in generation:
            count += len(list(decoder.feed(data, mono, False)))
        count += len(list(decoder.feed(b"", 0, True)))
    return count


def write_pty_input(fd, chunk):
    remaining = memoryview(chunk)
    while remaining:
        written = os.write(fd, remaining)
        if written <= 0:
            raise OSError("test PTY write made no progress")
        remaining = remaining[written:]


def next_test_write(previous, now, duration):
    # Keep the nominal byte rate while preventing scheduler stalls from creating
    # a catch-up burst in an unclocked PTY. Allow at most 2 ms of pacing debt.
    return max(previous, now - 0.002) + duration


def trial(
    seconds,
    kill=False,
    baud=115200,
    *,
    preserve=None,
    fmt=store.GNSS,
    sample=fixture,
    compact=False,
):
    module = {
        "gnss": "ofn_edge.gnss_test",
        "crsf": "ofn_edge.crsf_test",
        "mavlink": "ofn_mavlink.journal_test",
    }[fmt.name]
    with tempfile.TemporaryDirectory() as tmp:
        root = Path(tmp)
        m, s = pty.openpty()
        expected = bytearray()
        with subprocess.Popen(
            [sys.executable, "-m", module, tmp, os.ttyname(s), str(baud)],
            env=os.environ | {"OFN_BENCH_COMPACT": "1" if compact else "0"},
        ) as proc:
            try:
                until = time.monotonic() + 10
                while ac.snapshot(root, fmt.name).get("connection") != "CONNECTED":
                    if time.monotonic() > until or proc.poll() is not None:
                        raise RuntimeError("PTY startup failed")
                    time.sleep(0.03)
                start = time.monotonic()
                rate = baud / 10
                due = start
                for i in range(int(seconds * rate / len(sample(0)))):
                    data = sample(i)
                    due = next_test_write(due, time.monotonic(), len(data) / rate)
                    off = i % len(data)
                    for chunk in (data[:off], data[off:]):
                        if chunk:
                            write_pty_input(m, chunk)
                            expected.extend(chunk)
                    time.sleep(max(0, due - time.monotonic()))
                if kill:
                    proc.kill()
                else:
                    deadline = time.monotonic() + 2
                    while time.monotonic() < deadline and proc.poll() is None:
                        if ac.snapshot(root, fmt.name).get("bytes_received", 0) >= len(expected):
                            break
                        time.sleep(0.02)
                    proc.terminate()
                proc.wait(timeout=10)
                elapsed = time.monotonic() - start
            finally:
                if proc.poll() is None:
                    proc.kill()
                os.close(m)
                os.close(s)
        folder = next((root / "sessions").iterdir())
        raw_parts = store.parts(folder, fmt)
        raw = b"".join(x.read_bytes() for x in raw_parts)
        if preserve is not None:
            # Native upgrade trial only. Copy the sealed PTY journal after child exit.
            shutil.copytree(root, preserve)
        before = ac.snapshot(root, fmt.name)
        recovery_s = None
        recovery_state = None
        if kill:
            recovery_start = time.monotonic()
            with store.exclusive(root, fmt):
                store.recover(root, fmt=fmt)
                recovery_state = store.recover(root, True, fmt).get(folder.name)
            recovery_s = time.monotonic() - recovery_start
        stats = store.read(folder / ("recovery.json" if kill else "summary.json"))
        with closing(sqlite3.connect(root / (fmt.name + ".db"))) as db:
            count = db.execute("select count(*) from frames").fetchone()[0]
            ok = db.execute("pragma integrity_check").fetchone()[0] == "ok"
        segments = store.verify(folder, fmt)
        expected_count = (
            replayed_frames(raw_parts, fmt) if kill else len(list(fmt.decoder().feed(raw, 0, True)))
        )
        raw_prefix = expected.startswith(raw)
        match = raw == expected
        passed = bool(
            raw
            and ok
            and segments
            and raw_prefix
            and count == expected_count
            and (
                kill
                and proc.returncode == -9
                and recovery_state == "RECOVERED"
                or not kill
                and match
                and proc.returncode == 0
                and stats["state"] == "SEALED"
            )
        )
        child_usage = resource.getrusage(resource.RUSAGE_CHILDREN)
        return {
            "result": "PASS" if passed else "FAIL",
            "source": "SYNTHETIC_PTY",
            "signal": "SIGKILL" if kill else "SIGTERM",
            "baud": baud,
            "duration_s": elapsed,
            "nominal_bytes_per_second": rate,
            "max_pacing_debt_ms": 2,
            "sent": len(expected),
            "stored": len(raw),
            "lossless_gzip_bytes": len(gzip.compress(raw, mtime=0)),
            "byte_identical": match,
            "raw_prefix": raw_prefix,
            "first_raw_mismatch_offset": next(
                (
                    offset
                    for offset, (wanted, actual) in enumerate(zip(expected, raw, strict=False))
                    if wanted != actual
                ),
                None,
            )
            if not raw_prefix
            else None,
            "missing_bytes": len(expected) - len(raw),
            "missing_frames": len(expected) // len(sample(0)) * 2 - count,
            "last_watermark_lag_bytes": len(expected) - before.get("bytes_durable", 0),
            "frames": count,
            "expected_frames": expected_count,
            "sqlite_integrity": ok,
            "segments": segments,
            "dropped": before.get("dropped_bytes"),
            "peak_fsync_ms": before.get("peak_fsync_ms"),
            "max_read_to_sync_ms": before.get("max_read_to_sync_ms"),
            "max_read_to_commit_ms": before.get("max_read_to_commit_ms"),
            "write_batches": stats.get("write_batches"),
            "sync_calls": stats.get("sync_calls"),
            "index_commits": stats.get("index_commits"),
            "durability_over_5000_ms": stats.get("durability_over_5000_ms"),
            "deadline_5s_raw": "NOT_RUN"
            if kill
            else "PASS"
            if stats.get("max_read_to_sync_ms", 5001) <= 5000
            else "FAIL",
            "deadline_1s": "NOT_RUN"
            if kill
            else "PASS"
            if all(
                before.get(k, 1001) <= 1000
                for k in ("max_read_to_sync_ms", "max_read_to_commit_ms")
            )
            else "FAIL",
            "journal_bytes": {
                "database": (root / (fmt.name + ".db")).stat().st_size,
                "wal_peak_sampled": max(
                    stats.get("wal_peak_bytes", 0), before.get("wal_peak_bytes", 0)
                ),
                "raw": len(raw),
                "time_index": sum(p.stat().st_size for p in root.rglob("*.idx")),
                "metadata": sum(p.stat().st_size for p in root.rglob("*.json")),
            },
            "latency_ms": stats.get("latency_ms"),
            "projection_drops": before.get("projection_drops"),
            "input_queue_peak_sampled": max(
                stats.get("input_queue_peak_sampled", 0), before.get("input_queue_peak_sampled", 0)
            ),
            "write_bytes": stats.get("process_write_bytes", before.get("process_write_bytes")),
            "process_rss_peak_kib": stats.get("rss_peak_kib"),
            "process_cpu_s": stats.get("cpu_s"),
            "recovery_s": recovery_s,
            "recovery_state": recovery_state,
            "child_max_rss_kib": child_usage.ru_maxrss,
            "child_cpu_s": child_usage.ru_utime + child_usage.ru_stime,
        }


def physical(a):
    cfg = ac.load(a.config)
    model = PROCESS.model
    ram = os.sysconf("SC_PHYS_PAGES") * os.sysconf("SC_PAGE_SIZE")
    small = a.profile == "pi3"
    if platform.machine() != "aarch64" or not (
        ("Raspberry Pi 3 Model B " in model and 700e6 < ram < 1100e6)
        if small
        else ("Raspberry Pi 4 Model B " in model and 7e9 < ram < 9e9)
    ):
        return {"result": "NOT_RUN", "reason": "reference board required"}
    duration = 300
    if a.level == 5:
        if not a.confirm_long:
            return {"result": "BLOCKED", "reason": "--confirm-long required"}
        duration = (24 if small else 72) * 3600
    start = time.monotonic()
    cpu = time.process_time()
    stats = ac.record(cfg, threading.Event(), duration)
    seconds = time.monotonic() - start
    folder = cfg["root"] / "sessions" / stats["session_id"]
    memory = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
    pct = 100 * (time.process_time() - cpu) / seconds
    ended = time.monotonic()
    with closing(sqlite3.connect(cfg["root"] / "gnss.db")) as db:
        ok = db.execute("pragma integrity_check").fetchall() == [("ok",)]
    signals = stats.get("last_frame_ns")
    passed = (
        ok
        and stats["state"] == "SEALED"
        and stats["segments"] == store.verify(folder)
        and stats["bytes_received"] == stats["bytes_durable"]
        and stats.get("max_read_to_sync_ms", 1001) <= 1000
        and stats.get("max_read_to_commit_ms", 1001) <= 1000
        and signals
        and stats["first_frame_ns"] / 1e9 - start <= 10
        and ended - signals / 1e9 <= 10
        and stats.get("max_frame_gap_s", 11) <= 10
        and seconds >= duration
        and memory <= (100e6 if small else 150e6)
        and pct < (20 if small else 10)
    )
    return {
        **{
            k: stats.get(k)
            for k in (
                "session_id",
                "bytes_received",
                "bytes_durable",
                "messages",
                "indexed",
                "connections",
                "checksum_failures",
                "dropped_bytes",
                "segments",
                "peak_fsync_ms",
                "peak_temperature_c",
                "max_frame_gap_s",
                "recovery",
                "queue_overflows",
                "max_read_to_sync_ms",
                "max_read_to_commit_ms",
                "process_write_bytes",
            )
        },
        "cpu_pct_one_core": pct,
        "peak_rss_bytes": memory,
        "duration_s": seconds,
        "result": "BLOCKED" if not signals else "PASS" if passed else "FAIL",
        "position": "OBSERVED" if stats.get("last_fix") else "NOT_AVAILABLE",
        "integrity": ok,
        "raw_files": [
            {"file": file.name, "bytes": file.stat().st_size, "sha256": store.sha(file)}
            for file in store.parts(folder)
        ],
        "storage_mode": oct(cfg["root"].stat().st_mode & 0o777),
        "free_bytes": os.statvfs(folder).f_bavail * os.statvfs(folder).f_frsize,
        "serial_readable": os.access(cfg["receiver"]["device"], os.R_OK),
        "reason": None
        if passed
        else "review frame continuity, integrity, resource and timing thresholds",
    }


def run(a):
    level = 2 if a.action == "benchmark" else a.level
    node = "software"
    if level in (3, 5) and a.config.exists():
        node = ac.load(a.config)["node_id"]
    folder = (a.output or Path.home() / "ofn-results") / (
        "ofn-gnss-results-" + node + "-" + store.now().replace(":", "-") + "-" + uuid4().hex[:8]
    )
    folder.mkdir(mode=0o700, parents=True)
    for name in ("logs", "evidence"):
        (folder / name).mkdir()
    start = store.now()
    try:
        if level == 1:
            result = software()
        elif level in (2, 4):
            seconds = a.seconds or 5
            if seconds > 600:
                raise ValueError("PTY maximum 600s")
            result = trial(seconds, level == 4)
        else:
            result = physical(a)
    except (OSError, sqlite3.Error, RuntimeError, ValueError, subprocess.SubprocessError) as exc:
        result = {"result": "BLOCKED", "reason": type(exc).__name__}
    verdict = result["result"]
    identity = PROCESS.observe(node, None)
    result.update(
        board=PROCESS.model,
        architecture=platform.machine(),
        python=platform.python_version(),
        os_version=platform.release(),
        build=identity["running_package"],
        installed_build=identity["installed_package"],
        build_verification=identity["verification"],
    )
    if level in (3, 5):
        from .gnss_cli import service

        try:
            view = service("status", None)
            result["service"] = {k: view[k] for k in ("manager", "running", "verification")}
        except (OSError, ValueError, subprocess.SubprocessError):
            result["service"] = "UNKNOWN"
    result.update(
        kind="gnss_acceptance",
        device=node,
        profile=a.profile,
        level=level,
        started_at=start,
        finished_at=store.now(),
        reboot_recovery="NOT_RUN",
        physical_power_cut="NOT_RUN",
    )
    for name, val in {
        "report": result,
        "gnss-summary": result,
        "build-info": {
            k: identity[k]
            for k in ("installed_package", "running_package", "verification", "process_started_at")
        }
        | {"version": PROCESS.version, "identity": PROCESS.running},
        "device-info": {"board": PROCESS.model, "node": node},
        "system-info": {
            "os": platform.freedesktop_os_release().get("PRETTY_NAME", "UNKNOWN")
            if Path("/etc/os-release").exists()
            else "UNKNOWN",
            "kernel": platform.release(),
            "architecture": platform.machine(),
            "python": platform.python_version(),
        },
        "recovery-report": result if level == 4 else {"result": "NOT_RUN"},
    }.items():
        store.save(folder / (name + ".json"), val)
    (folder / "report.md").write_text(
        f"# GNSS Level {level} • {verdict}\n\n" + json.dumps(result, indent=2)
    )
    case = "" if verdict == "PASS" else "<failure/>" if verdict == "FAIL" else "<skipped/>"
    (folder / "junit.xml").write_text(
        f'<testsuite tests="1"><testcase name="GNSS-Level-{level}">{case}</testcase></testsuite>'
    )
    for name, items in (
        ("message", result.get("messages", {"frames": result.get("frames")})),
        (
            "resource",
            {
                k: v
                for k, v in result.items()
                if any(s in k for s in ("cpu", "rss", "fsync", "bytes", "temp"))
            },
        ),
    ):
        with (folder / (name + "-statistics.csv")).open("w") as f:
            csv.writer(f).writerows(items.items())
    store.save(
        folder / "logs" / "outcome.json",
        {
            k: result.get(k)
            for k in ("started_at", "finished_at", "level", "result", "reason", "signal")
        },
    )
    store.save(
        folder / "evidence" / "persistence.json",
        {
            k: v
            for k, v in result.items()
            if k
            in (
                "byte_identical",
                "sent",
                "stored",
                "segments",
                "integrity",
                "bytes_received",
                "bytes_durable",
                "missing_bytes",
                "max_read_to_sync_ms",
                "max_read_to_commit_ms",
            )
        },
    )
    (folder / "SHA256SUMS").write_text(
        "".join(
            f"{store.sha(path)}  {path.relative_to(folder)}\n"
            for path in sorted(folder.rglob("*"))
            if path.is_file()
        )
    )
    archive = Path(str(folder) + ".tar.gz")
    with tarfile.open(archive, "x:gz") as tar:
        tar.add(folder, arcname=folder.name)
    return result | {"archive": str(archive)}


if __name__ == "__main__":
    child(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]))
