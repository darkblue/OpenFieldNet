"""Local passive CRSF acquisition, diagnostics and bounded history export."""

import argparse
import fcntl
import json
import os
import re
import select
import signal
import sqlite3
import subprocess
import sys
import threading
import time
from contextlib import closing, contextmanager
from pathlib import Path

from . import acquisition as ac
from . import gnss_store as store
from .crsf_stream import TOPICS, Stream
from .gnss_cli import export, service
from .linux_baud import UnsupportedBaudrate
from .provenance import PROCESS

CRSF = store.JournalFormat("crsf", ".crsf", Stream, tuple(TOPICS.values()))
STATES = frozenset(
    (
        "WAITING_DEVICE",
        "CONNECTED",
        "NO_VALID_FRAMES",
        "STALE",
        "DISCONNECTED",
        "DEVICE_BUSY",
        "IDENTITY_MISMATCH",
        "PERMISSION_DENIED",
        "STORAGE_BLOCKED",
        "UNSUPPORTED_BAUDRATE",
        "SEALED",
        "PARTIAL",
        "UNKNOWN",
    )
)


def aggregate_status(protocol="crsf") -> dict:
    """Only summary fields are exposed through ordinary Edge diagnostics."""
    installed = (PROCESS.root / f"bin/ofn-{protocol}").is_file()
    try:
        path = ac.config_path(protocol)
        if not path.exists():
            return {
                "installed": installed,
                "configured": False,
                "running": None,
                "state": "UNKNOWN",
            }
        cfg = ac.load(path, protocol)
        if not cfg["receiver"]["enabled"]:
            return {
                "installed": installed,
                "configured": True,
                "running": False,
                "state": "DISABLED",
            }
        store.private_directory(cfg["root"])
        snapshot = ac.snapshot(cfg["root"], protocol)
        fresh = (
            snapshot.get("fresh") is True and snapshot.get("config_sha256") == cfg["config_digest"]
        )
        state = snapshot.get("state")
        if not isinstance(state, str) or state not in STATES:
            fresh = False
        return {
            "installed": installed,
            "configured": True,
            "running": True if fresh else None,
            "state": state if fresh else "UNKNOWN",
            "stale": not fresh or state == "STALE",
            **{
                key: snapshot.get(key) if fresh else None
                for key in (
                    "session_id",
                    "build",
                    "last_observation_ns",
                    "bytes_received",
                    "valid_frames",
                    "crc_ok_frames",
                    "crc_error_frames",
                    "sqlite",
                    "last_anomaly",
                )
            },
        }
    except (ValueError, OSError, KeyError, TypeError):
        return {"installed": installed, "configured": None, "running": None, "state": "UNKNOWN"}


@contextmanager
def maintenance_guard():
    if PROCESS.root.parent.name != "releases":
        yield
        return
    with (PROCESS.root.parent.parent / ".install.lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_SH | fcntl.LOCK_NB)
        if PROCESS.current.resolve() != PROCESS.root:
            raise ValueError("stale installation; retry using current")
        yield


def probe(receiver: dict, seconds: float, fmt=CRSF) -> dict:
    counts = {"bytes": 0, "crc_ok": 0, "recognized": 0}
    if not receiver.get("enabled", True):
        return counts | {"state": "DISABLED"}
    try:
        with ac.opened(receiver, receiver["baudrate"]) as (fd, identity):
            parser = fmt.decoder()
            deadline = time.monotonic() + seconds
            while time.monotonic() < deadline:
                if not select.select([fd], [], [], 0.2)[0]:
                    continue
                block = os.read(fd, 16384)
                if not block:
                    return counts | {"state": "DISCONNECTED", "device": identity}
                counts["bytes"] += len(block)
                for _, _, _, status, values in parser.feed(block):
                    if status == "OK":
                        counts["crc_ok"] += 1
                        if not (values.get("invalid") or values.get("unknown")):
                            counts["recognized"] += 1
            return counts | {
                "device": identity,
                "baudrate": receiver["baudrate"],
                "state": "CONNECTED" if counts["recognized"] else "NO_VALID_FRAMES",
            }
    except UnsupportedBaudrate:
        state = "UNSUPPORTED_BAUDRATE"
    except BlockingIOError:
        state = "DEVICE_BUSY"
    except PermissionError:
        state = "PERMISSION_DENIED"
    except FileNotFoundError:
        state = "WAITING_DEVICE"
    except ValueError:
        state = "IDENTITY_MISMATCH"
    except OSError:
        state = "DISCONNECTED"
    return counts | {"state": state, "requested_baudrate": receiver["baudrate"]}


def execute(args: argparse.Namespace, fmt=CRSF, test_report=None):
    action = args.action
    if action == "devices":
        return list(ac.devices())
    if action == "service":
        return service(args.verb, args.approve, fmt)
    if action in ("self-test", "benchmark"):
        from .crsf_test import report

        with maintenance_guard():
            return (test_report or report)(args)
    cfg = ac.load(args.config, fmt.name)
    root = cfg["root"]
    if action == "validate":
        if root.exists():
            store.private_directory(root)
        return {"valid": True, "root": str(root), "baudrate": cfg["receiver"]["baudrate"]}
    if action == "status":
        return ac.snapshot(root, fmt.name) if cfg["receiver"]["enabled"] else {"state": "DISABLED"}
    if action == "probe":
        return probe(cfg["receiver"], min(args.seconds or 3, 10), fmt)
    if action == "record":
        stop = threading.Event()
        for sig in (signal.SIGTERM, signal.SIGINT):
            signal.signal(sig, lambda *_: stop.set())
        with maintenance_guard():
            return ac.record(cfg, stop, args.seconds, fmt=fmt)
    if action == "recover":
        with maintenance_guard(), store.exclusive(root, fmt):
            if args.rebuild_index:
                # Preserve the database and sidecars before regeneration from journal.
                backup = root / ("index-backup-" + str(time.time_ns()))
                backup.mkdir(mode=0o700)
                for suffix in ("", "-wal", "-shm"):
                    source = root / (fmt.name + ".db" + suffix)
                    if source.exists():
                        source.rename(backup / source.name)
                store.syncdir(root)
                store.syncdir(backup)
            return store.recover(root, True, fmt)
    store.private_directory(root)
    if action == "check-store":
        with closing(
            sqlite3.connect((root / (fmt.name + ".db")).as_uri() + "?mode=ro", uri=True)
        ) as db:
            return {
                "integrity": [row[0] for row in db.execute("PRAGMA quick_check").fetchmany(10)],
                "indexed": db.execute("SELECT count(*) FROM frames").fetchone()[0],
            }
    if action == "sessions":
        return sorted(
            p.name
            for p in (root / "sessions").glob("session-*")
            if p.is_dir() and not p.is_symlink()
        )
    if not re.fullmatch(r"session-[a-f0-9]{32}", args.session or ""):
        raise ValueError("select a valid --session")
    folder = root / "sessions" / args.session
    store.private_directory(folder)
    if action == "describe":
        return {
            "metadata": store.read(folder / "session.json"),
            "summary": store.read(folder / "summary.json"),
            "verified_segments": store.verify(folder, fmt),
        }
    return export(folder, args, fmt)


def main(fmt=CRSF, test_report=None) -> int:
    os.umask(0o077)
    parser = argparse.ArgumentParser(
        description=f"Passive {fmt.name.upper()} recorder and offline review",
        formatter_class=argparse.RawTextHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=PROCESS.version)
    parser.add_argument(
        "--build-info",
        action="version",
        version=json.dumps(PROCESS.observe(fmt.name.upper(), None)),
    )
    parser.add_argument(
        "action",
        choices=(
            "devices",
            "validate",
            "probe",
            "status",
            "record",
            "sessions",
            "describe",
            "check-store",
            "recover",
            "export",
            "self-test",
            "benchmark",
            "service",
        ),
    )
    parser.add_argument("verb", nargs="?")
    parser.add_argument("--config", type=Path)
    parser.add_argument("--seconds", type=float)
    parser.add_argument("--session")
    parser.add_argument("--start", type=int, default=0)
    parser.add_argument("--limit", type=int, default=2000)
    parser.add_argument(
        "--format", choices=("json", "csv", "raw", "raw-gzip", "reference"), default="json"
    )
    parser.add_argument("--output", type=Path)
    parser.add_argument("--json", action="store_true")
    parser.add_argument("--approve")
    parser.add_argument("--rebuild-index", action="store_true")
    parser.add_argument("--level", type=int, choices=range(6), default=2)
    parser.add_argument("--profile", choices=("pi3", "pi4"), default="pi4")
    parser.add_argument("--confirm-long", action="store_true")
    parser.add_argument("--parallel-gnss", action="store_true")
    args = parser.parse_args()
    try:
        if args.seconds is not None and not 0 < args.seconds <= 259200:
            raise ValueError("invalid duration")
        if not 0 < args.limit <= 5000 or not 0 <= args.start < 2**63:
            raise ValueError("invalid page")
        args.config = args.config or ac.config_path(fmt.name)
        result = execute(args, fmt, test_report)
        print(json.dumps(result, indent=None if args.json else 2, allow_nan=False))
        if isinstance(result, dict) and (
            result.get("result") in ("FAIL", "BLOCKED") or result.get("sqlite") == "DEGRADED"
        ):
            return 2
    except (
        OSError,
        ValueError,
        KeyError,
        TypeError,
        sqlite3.Error,
        subprocess.SubprocessError,
        RuntimeError,
    ) as exc:
        print(json.dumps({"result": "BLOCKED", "reason": str(exc)}), file=sys.stderr)
        return 2
    return 0
