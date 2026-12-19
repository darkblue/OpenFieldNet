"""CRSF acceptance reports. Synthetic input is confined to the shared PTY harness."""

import os
import shutil
import signal
import sqlite3
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path
from uuid import uuid4
from xml.etree import ElementTree

from . import acquisition as ac
from . import gnss_store as store
from .crsf_cli import CRSF, probe
from .crsf_stream import Stream, crc8
from .gnss_test import child, trial
from .provenance import PROCESS


def sample(index: int) -> bytes:
    """Synthetic fixture consumed only by tests and the PTY master."""
    rc = sum(((index + n) % 2048) << (11 * n) for n in range(16))
    frames = (
        b"\x14" + bytes((70, 0, 88, 251, 0, 7, 4, 81, 92, 3)),
        b"\x16" + rc.to_bytes(22, "little"),
    )
    return b"".join(
        b"\xc8" + bytes((len(body) + 1,)) + body + bytes((crc8(body),)) for body in frames
    )


def pty_trial(seconds, kill=False, baud=420000, *, preserve=None):
    return trial(seconds, kill, baud, preserve=preserve, fmt=CRSF, sample=sample)


def physical(args, fmt=CRSF) -> dict:
    expected = "Raspberry Pi 3 Model B " if args.profile == "pi3" else "Raspberry Pi 4 Model B "
    if os.uname().machine != "aarch64" or expected not in PROCESS.model:
        return {"result": "NOT_RUN", "reason": "matching Raspberry Pi required"}
    cfg = ac.load(args.config, fmt.name)
    if not cfg["receiver"]["enabled"]:
        return {"result": "NOT_RUN", "reason": "configured receiver disabled"}
    if (fmt.name != "crsf" or args.level != 0) and (
        args.approve != cfg["receiver"]["id"] or (args.level == 5 and not args.confirm_long)
    ):
        return {
            "result": "NOT_RUN",
            "reason": "approve the configured receiver ID and confirm endurance",
        }
    info = ac.identify(cfg["receiver"]["device"])
    safe_device = {key: info[key] for key in ("driver", "vid", "pid")}
    if args.level == 0:
        free = shutil.disk_usage(cfg["root"] if cfg["root"].exists() else cfg["root"].parent).free
        status = probe(cfg["receiver"], 1, fmt)
        return {
            "result": "PASS"
            if status["state"] in ("CONNECTED", "NO_VALID_FRAMES")
            and free >= cfg["min_free_mib"] * store.MIB
            else "FAIL",
            "device": safe_device,
            "serial_state": status["state"],
            "free_bytes": free,
        }
    stop = threading.Event()
    handlers = {
        sig: signal.signal(sig, lambda *_: stop.set()) for sig in (signal.SIGINT, signal.SIGTERM)
    }
    start = time.monotonic()
    seconds = (
        (86400 if args.profile == "pi3" else 259200) if args.level == 5 else (args.seconds or 300)
    )
    try:
        result = ac.record(cfg, stop, seconds, fmt=fmt)
    finally:
        for sig, handler in handlers.items():
            signal.signal(sig, handler)
    duration = time.monotonic() - start
    with closing(
        sqlite3.connect((cfg["root"] / (fmt.name + ".db")).as_uri() + "?mode=ro", uri=True)
    ) as db:
        integrity = db.execute("PRAGMA quick_check").fetchone()[0]
    segments = store.verify(cfg["root"] / "sessions" / result["session_id"], fmt)
    passed = (
        duration >= seconds
        and result["state"] == "SEALED"
        and integrity == "ok"
        and segments > 0
        and result.get("valid_frames", 0) > 0
        and result.get("dropped_bytes", 0) == 0
        and result.get("bytes_received", 0) == result.get("bytes_durable", -1)
    )
    return {
        key: result.get(key)
        for key in (
            "bytes_received",
            "bytes_durable",
            "dropped_bytes",
            "crc_ok_frames",
            "valid_frames",
            "crc_error_frames",
            "session_id",
            "free_bytes",
            "latency_ms",
            "cpu_s",
            "rss_peak_kib",
            "process_write_bytes",
            "peak_temperature_c",
            "queue",
        )
    } | {
        "result": "PASS" if passed else "FAIL",
        "device": safe_device,
        "integrity": integrity,
        "segments": segments,
        "duration_s": duration,
        "requested_seconds": seconds,
        "reason": None if passed else "duration, capture or integrity checks incomplete",
    }


def software(args) -> dict:
    if args.level == 1:
        data = sample(42)
        frames = list(Stream().feed(data, final=True))
        passed = len(frames) == 2 and frames[1][4].get("channels_raw") == list(range(42, 58))
        return {"result": "PASS" if passed else "FAIL", "frames": len(frames)}
    seconds = min(args.seconds or 3, 60)
    if args.parallel_gnss:
        with ThreadPoolExecutor(max_workers=2) as executor:
            gnss = executor.submit(trial, seconds)
            crsf = pty_trial(seconds, args.level == 4)
            other = gnss.result()
        return {
            "result": "PASS" if crsf["result"] == other["result"] == "PASS" else "FAIL",
            "crsf": crsf,
            "gnss": other,
            "cpu_accounting": "aggregate child usage, overlapping runs",
        }
    return pty_trial(seconds, args.level == 4)


def report(args, fmt=CRSF, software_trial=software) -> dict:
    if args.action == "benchmark":
        args.level = 2
    started = store.now()
    try:
        result = physical(args, fmt) if args.level in (0, 3, 5) else software_trial(args)
    except FileNotFoundError:
        result = {"result": "NOT_AVAILABLE", "reason": "device or configuration missing"}
    except (OSError, ValueError, KeyError, sqlite3.Error, RuntimeError) as exc:
        result = {"result": "FAIL", "reason": type(exc).__name__}
    result.update(
        schema_version=1,
        kind=fmt.name + "_acceptance",
        level=args.level,
        scope="SOFTWARE" if args.level in (1, 2, 4) else "PHYSICAL",
        software=PROCESS.version,
        build=PROCESS.running,
        board=PROCESS.model,
        architecture=os.uname().machine,
        kernel=os.uname().release,
        python=sys.version.split()[0],
        started_at=started,
        finished_at=store.now(),
        power_loss="NOT_RUN",
    )
    folder = (
        args.output or Path.home() / "ofn-results"
    ) / f"{fmt.name}-level-{args.level}-{uuid4().hex}"
    folder.mkdir(mode=0o700, parents=True)
    store.save(folder / "report.json", result)
    (folder / "summary.md").write_text(
        f"# {fmt.name.upper()} Level {args.level}\n\n{result['result']} · {result['scope']}\n"
    )
    suite = ElementTree.Element("testsuite", tests="1")
    case = ElementTree.SubElement(suite, "testcase", name=f"{fmt.name.upper()} Level {args.level}")
    if result["result"] != "PASS":
        ElementTree.SubElement(case, "failure" if result["result"] == "FAIL" else "skipped")
    ElementTree.ElementTree(suite).write(folder / "junit.xml", encoding="utf-8")
    (folder / "SHA256SUMS").write_text(
        "".join(f"{store.sha(path)}  {path.name}\n" for path in sorted(folder.iterdir()))
    )
    return result | {"report_directory": str(folder)}


if __name__ == "__main__":
    child(Path(sys.argv[1]), sys.argv[2], int(sys.argv[3]), CRSF)
