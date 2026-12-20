"""Remote ID bench input, independent recording, diagnostics and review."""

import argparse
import json
import os
import signal
import stat
import tempfile
import threading
import time
from datetime import datetime
from pathlib import Path

from . import acquisition, crsf_cli, gnss_store
from .provenance import PROCESS
from .remoteid import REMOTEID, decode, messages
from .remoteid_radio import Filter, capabilities, capture

MAX_BYTES = 128 * 1024 * 1024
MAX_ROW = 2048


def file_records(path: Path):
    """Read one consented transmitter's payloads as bounded JSON lines."""
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or not 0 < info.st_size <= MAX_BYTES:
            raise ValueError("use a regular capture file within 128 MiB")
        remaining = info.st_size
        while line := stream.readline(MAX_ROW + 1):
            remaining -= len(line)
            if remaining < 0 or len(line) > MAX_ROW or not line.endswith(b"\n"):
                raise ValueError("invalid capture file boundary")
            item = json.loads(line)
            if set(item) != {"payload", "received_utc"}:
                raise ValueError("unexpected capture fields")
            wall = 0
            if item["received_utc"] is not None:
                at = datetime.fromisoformat(item["received_utc"])
                if at.tzinfo is None or not 1970 <= at.year <= 2200:
                    raise ValueError("use explicit UTC offset and a supported calendar")
                wall = int(at.timestamp() * 1e9)
            yield wall, bytes.fromhex(item["payload"])


def record_history(cfg, records, *, synthetic=False):
    filt = Filter()
    root = cfg["root"]
    meta = {
        "node_id": cfg["node_id"],
        "receiver_id": cfg["receiver"]["id"],
        "boot_id": acquisition.BOOT if synthetic else "UNKNOWN",
        "protocol": "remoteid",
        "source": "SYNTHETIC" if synthetic else "RECORDED",
        "version": PROCESS.version,
        "build": PROCESS.running,
        "config_sha256": cfg["config_digest"],
    }
    with gnss_store.exclusive(root, REMOTEID):
        writer = gnss_store.Writer(root, meta, cfg, REMOTEID)
        if cfg["max_history_mib"]:
            from .history_lifecycle import Retention

            writer.apply_quota_snapshot(Retention(root, REMOTEID, cfg).footprint(), 0)
        try:
            for sequence, (wall, data) in enumerate(records, start=1):
                for wire in filt.observations(
                    "file", 4 if synthetic else 3, 0, data, wall or sequence
                ):
                    writer.stats["bytes_received"] += len(wire)
                    writer.append((wall, time.monotonic_ns() if synthetic else 0, 1, wire))
                    if time.monotonic() >= writer.due:
                        writer.sync()
                    if writer.total >= cfg["session_max_mib"] * gnss_store.MIB:
                        raise ValueError("import too large for one session")
        except (OSError, ValueError, TypeError, KeyError):
            writer.stats["partial_tail_bytes"] = 1
            writer.close("IMPORT_INTERRUPTED")
            raise
        writer.stats["packet_counts"] = dict(filt.counts)
        writer.stats["partial_tail_bytes"] = 0 if writer.stats["bytes_received"] else 1
        return writer.close("OFFLINE_IMPORT")


def sample_location(sequence: int) -> bytes:
    """Deterministic fictional test fixture, used only in software."""
    import struct

    return b"\x12" + struct.pack(
        "<BBBbiiHHHBBHBB",
        0,
        90,
        48,
        0,
        12345600,
        23456000 + sequence,
        0,
        2100,
        0,
        0x54,
        0x43,
        sequence % 36000,
        1,
        0,
    )


def selftest(args) -> dict:
    if args.action == "self-test" and args.level in (3, 5):
        return {
            "result": "NOT_RUN",
            "hardware": "NOT_RUN",
            "reason": "physical bench evidence required",
        }
    total = 4096 if args.action == "benchmark" else 16
    with tempfile.TemporaryDirectory(prefix="ofn-remoteid-test-") as tmp:
        root = Path(tmp)
        cfg = {key: bounds[0] for key, bounds in acquisition.LIMITS.items()} | {
            "min_free_mib": 1,
            "root": root,
            "receiver": {"id": "test"},
            "node_id": "lab",
            "config_digest": None,
        }
        start = time.monotonic()
        summary = record_history(
            cfg, ((time.time_ns(), sample_location(i)) for i in range(total)), synthetic=True
        )
        elapsed = time.monotonic() - start
        folder = root / "sessions" / summary["session_id"]
        with gnss_store.exclusive(root, REMOTEID):
            rebuilt = gnss_store.recover(root, True, REMOTEID).get(folder.name)
        passed = (
            summary["state"] == "SEALED" and summary["indexed"] == total and rebuilt == "RECOVERED"
        )
        result = {
            "result": "PASS" if passed else "FAIL",
            "source": "SYNTHETIC",
            "hardware": "NOT_RUN",
            "build": PROCESS.observe("REMOTEID", None),
            "elapsed_s": elapsed,
            "rebuild": rebuilt,
            "records": total,
            "stored": summary["indexed"],
            "segments": gnss_store.verify(folder, REMOTEID),
            "volume_bytes": sum(p.stat().st_size for p in root.rglob("*") if p.is_file()),
            **{
                key: summary.get(key)
                for key in ("latency_ms", "cpu_s", "rss_peak_kib", "bytes_durable")
            },
        }
        if args.output:
            with args.output.open("x") as out:
                json.dump(result, out, indent=2)
        return result


def execute(args: argparse.Namespace):
    if args.action == "devices":
        return capabilities()
    if args.action in ("self-test", "benchmark"):
        return selftest(args)
    if args.action not in ("decode", "import", "record", "validate", "probe", "status"):
        return crsf_cli.execute(args, REMOTEID)
    if args.action in ("decode", "import") and args.input is None:
        raise ValueError("select --input")
    if args.action == "decode":
        result: list[dict] = []
        for _, data in file_records(args.input):
            result.extend(decode(x) for x in messages(data))
            if len(result) > args.limit:
                raise ValueError("set a bounded decoder report limit or import the capture")
        return {"source": "RECORDED", "observations": result}
    cfg = acquisition.load(args.config, "remoteid")
    if args.action == "validate":
        if cfg["root"].exists():
            gnss_store.private_directory(cfg["root"])
        return {
            "valid": True,
            "controller": cfg["receiver"]["controller"],
            "enabled": cfg["receiver"]["enabled"],
        }
    if args.action == "status":
        from .observatory import collector

        return collector("remoteid", args.config)
    if args.action == "probe":
        return capabilities() | {"recorder": acquisition.snapshot(cfg["root"], "remoteid")}
    if args.action == "import":
        if args.approve != "authorized-history":
            raise ValueError("use --approve authorized-history for authorized bench files")
        with crsf_cli.maintenance_guard():
            history = record_history(cfg, file_records(args.input))
        return history | {"result": "PASS" if history["state"] == "SEALED" else "FAIL"}
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    with crsf_cli.maintenance_guard():
        return acquisition.record(cfg, stop, args.seconds, fmt=REMOTEID, provider=capture)


def main() -> int:
    return crsf_cli.main(REMOTEID, dispatch=execute)
