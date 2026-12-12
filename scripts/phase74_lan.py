"""Send and archive synthetic temperatures over a dedicated TLS benchmark key."""

import argparse
import json
import platform
import re
import resource
import sqlite3
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from queue import Empty, Full, Queue
from threading import Event, Lock
from typing import Literal
from uuid import UUID, uuid4

from ofn_transport import Frame, Transport
from ofn_transport.mqtt import MqttTransport


def interface_bytes(name: str | None) -> dict | None:
    if not name or not re.fullmatch(r"[a-zA-Z0-9_.-]+", name) or name in (".", ".."):
        return None
    root = Path("/sys/class/net") / name / "statistics"
    try:
        return {
            direction: int((root / f"{direction}_bytes").read_text()) for direction in ("rx", "tx")
        }
    except (OSError, ValueError):
        return None


def temperature() -> list[float]:
    values = []
    for path in Path("/sys/class/thermal").glob("thermal_zone*/temp"):
        try:
            values.append(int(path.read_text()) / 1000)
        except (OSError, ValueError):
            continue
    return values


def payload(frame: Frame, key: str, experiment: str) -> dict | None:
    if frame.topic != key or frame.retained or frame.replayed or len(frame.payload) > 512:
        return None
    try:
        row = json.loads(frame.payload)
        if (
            not isinstance(row, dict)
            or row.get("experiment") != experiment
            or row.get("source") != "synthetic-temperature"
        ):
            return None
        if type(row.get("sequence")) is not int or not 0 <= row["sequence"] < 60_000:
            return None
        UUID(row["source_session"])
        if datetime.fromisoformat(row["generated_utc"]).utcoffset() is None:
            return None
        if type(row["temperature_c"]) not in (float, int) or not 0 <= row["temperature_c"] <= 100:
            return None
        return row
    except (ValueError, KeyError, TypeError, AttributeError):
        return None


def sequence_map(sequences) -> str:
    bits = bytearray(7500)
    for sequence in sequences:
        bits[sequence // 8] |= 1 << (sequence % 8)
    return bits.hex()


def receive_samples(db, queue: Queue, seconds: int, key: str, experiment: str) -> dict:
    db.executescript("""
        PRAGMA journal_mode=WAL;
        CREATE TABLE IF NOT EXISTS originals (session TEXT, seq INTEGER, PRIMARY KEY(session,seq));
        CREATE TABLE IF NOT EXISTS receives (id TEXT PRIMARY KEY, source_session TEXT, seq INTEGER, utc TEXT, payload TEXT);
    """)
    end = time.monotonic() + seconds
    counts = {"received": 0, "duplicate": 0, "reordered": 0, "invalid": 0}
    latest = dict(db.execute("SELECT session, MAX(seq) FROM originals GROUP BY session"))
    receiving_sessions: set[str] = set()
    started = time.monotonic()
    last = None
    # Commit a batch, then advance counters. Capture time remains the callback time.
    while time.monotonic() < end:
        try:
            frame, observed = queue.get(timeout=max(0.001, min(0.3, end - time.monotonic())))
        except Empty:
            continue
        batch = [(frame, observed)]
        for _ in range(31):
            try:
                batch.append(queue.get_nowait())
            except Empty:
                break
        with db:
            for frame, observed in batch:
                row = payload(frame, key, experiment)
                if row is None:
                    counts["invalid"] += 1
                    continue
                session, seq = row["source_session"], row["sequence"]
                receiving_sessions.add(session)
                fresh = db.execute(
                    "INSERT OR IGNORE INTO originals VALUES(?,?)", (session, seq)
                ).rowcount
                db.execute(
                    "INSERT INTO receives VALUES(?,?,?,?,?)",
                    (str(uuid4()), session, seq, frame.received_at.isoformat(), json.dumps(row)),
                )
                counts["received"] += 1
                counts["duplicate"] += not fresh
                if fresh:
                    counts["reordered"] += seq < latest.get(session, -1)
                    latest[session] = max(seq, latest.get(session, seq))
                last = observed
    source_session = next(iter(receiving_sessions)) if len(receiving_sessions) == 1 else None
    return counts | {
        "source_session": source_session,
        "persisted_sequences": (
            sequence_map(
                seq
                for (seq,) in db.execute(
                    "SELECT seq FROM originals WHERE session=?", (source_session,)
                )
            )
            if source_session is not None
            else None
        ),
        "source_sessions": len(receiving_sessions),
        "last_local_receive_s": None if last is None else max(0, last - started),
        "queue_remaining_at_stop": queue.qsize(),
        "one_way_delay_ms": None,
        "rtt_ms": None,
        "clock_quality": "UNVERIFIED_ACROSS_NODES",
    }


def run(args: argparse.Namespace) -> dict:
    experiment = str(args.experiment)
    identity = args.identity
    protocol: Transport
    key = f"ofn/lab/phase05/phase74/{experiment}/synthetic-temperature"
    if args.transport == "mqtt":
        protocol = MqttTransport(
            identity, host=args.host, port=args.port or 8883, certs=str(args.certs)
        )
    else:
        from ofn_transport.zenoh import ZenohTransport

        protocol = ZenohTransport(identity, f"tls/{args.host}:{args.port or 7447}", args.certs)
    queue: Queue = Queue(maxsize=256)
    dropped = 0
    queued = 0
    ingress_lock = Lock()
    ready = Event()
    connection_events: list[dict] = []

    def on_ready(connected: bool):
        if len(connection_events) < 128:
            connection_events.append({"at": datetime.now(UTC).isoformat(), "ready": connected})
        if connected:
            ready.set()

    def on_receive(frame: Frame):
        nonlocal dropped, queued
        with ingress_lock:
            try:
                queue.put_nowait((frame, time.monotonic()))
                queued += 1
            except Full:
                dropped += 1

    before_bytes = interface_bytes(args.interface)
    cpu, start = time.process_time(), time.monotonic()
    before_temp = temperature()
    clock = datetime.now(UTC)
    subscriptions: list[tuple[str, Literal[0, 1, 2]]] = [(key, 0)] if args.role == "receive" else []
    protocol.start(subscriptions, on_receive, on_ready)
    try:
        if not ready.wait(10):
            return {
                "status": "BLOCKED",
                "reason": "transport_not_ready",
                "connection_events": connection_events,
            }
        if args.ready_file:
            args.ready_file.write_text("ready\n")
        if args.role == "publish":
            session = str(uuid4())
            schedule = time.monotonic()
            offered = args.hz * args.seconds
            accepted = []
            for sequence in range(offered):
                time.sleep(max(0, schedule + sequence / args.hz - time.monotonic()))
                data = {
                    "experiment": experiment,
                    "source_session": session,
                    "source": "synthetic-temperature",
                    "sequence": sequence,
                    "generated_utc": datetime.now(UTC).isoformat(),
                    "temperature_c": 20 + (sequence % 30) / 10,
                }
                if protocol.publish(key, json.dumps(data).encode()):
                    accepted.append(sequence)
            results = {
                "offered": offered,
                "accepted_by_adapter": len(accepted),
                "accepted_sequences": sequence_map(accepted),
                "source_session": session,
            }
        else:
            with closing(sqlite3.connect(args.database)) as db:
                results = receive_samples(db, queue, args.seconds, key, experiment)
                wal = args.database.with_name(args.database.name + "-wal")
                results.update(
                    sqlite_integrity=db.execute("PRAGMA integrity_check(1)").fetchone()[0] == "ok",
                    sqlite_bytes=args.database.stat().st_size,
                    wal_bytes=wal.stat().st_size if wal.exists() else 0,
                )
    finally:
        protocol.stop()
    if args.role == "receive":
        results.update(
            callback_received=queued + dropped,
            queued=queued,
            queue_remaining_at_stop=queue.qsize(),
        )
    after = interface_bytes(args.interface)
    return {
        "status": "OBSERVED",
        "scope": "SYNTHETIC_TEMPERATURE",
        "experiment": experiment,
        "role": args.role,
        "transport": args.transport,
        "architecture": platform.machine(),
        "platform": platform.platform(),
        "started_at": clock.isoformat(),
        "ended_at": datetime.now(UTC).isoformat(),
        "seconds": time.monotonic() - start,
        "configured_sampling_seconds": args.seconds,
        "cpu_seconds": time.process_time() - cpu,
        "peak_rss_kib": resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
        "temperature_c_before": before_temp,
        "temperature_c_after": temperature(),
        "interface_bytes_delta": {k: after[k] - before_bytes[k] for k in after}
        if before_bytes and after
        else None,
        "queue_overflow": dropped,
        "connection_events": connection_events,
        **results,
    }


def main() -> None:
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("role", choices=["publish", "receive"])
    cli.add_argument("--transport", choices=["mqtt", "zenoh"], default="mqtt")
    cli.add_argument(
        "--identity",
        choices=[
            "bench-pub",
            "bench-sub",
            "station-fixed-01",
            "station-fixed-02",
            "station-mobile-01",
        ],
        required=True,
    )
    cli.add_argument("--certs", required=True, type=Path)
    cli.add_argument("--host", required=True)
    cli.add_argument("--port", type=int)
    cli.add_argument("--experiment", required=True, type=UUID)
    cli.add_argument("--seconds", type=int, choices=range(1, 301), default=30, metavar="1..300")
    cli.add_argument("--hz", type=int, choices=range(1, 201), default=10, metavar="1..200")
    cli.add_argument("--interface")
    cli.add_argument("--ready-file", type=Path)
    cli.add_argument("--output", required=True, type=Path)
    cli.add_argument("--database", type=Path)
    args = cli.parse_args()
    if args.role == "receive" and (args.database is None or args.identity == "bench-pub"):
        cli.error("receive requires a database path and a subscriber identity")
    if args.role == "publish" and args.identity != "bench-pub":
        cli.error("publish requires the synthetic benchmark publisher identity")
    if not re.fullmatch(r"[a-zA-Z0-9.-]+", args.host):
        cli.error("provide a lab DNS name or IPv4 address matching the TLS certificate")
    report = run(args)
    with args.output.open("w") as f:
        json.dump(report, f, indent=2)
    if report["status"] != "OBSERVED":
        raise SystemExit(2)


if __name__ == "__main__":
    main()
