"""Append-only wire data and rebuildable local GNSS projection."""

import fcntl
import hashlib
import json
import os
import queue
import resource
import shutil
import sqlite3
import struct
import tempfile
import threading
import time
from collections import Counter, deque
from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Protocol
from uuid import uuid4

from .gnss_stream import MON, NAV, Stream
from .protocols import PROTOCOLS
from .storage_guard import private_directory

STAMP = struct.Struct("<QQQII")  # raw offset, wall ns, monotonic ns, size, connection epoch
MIB = 1024**2


class Decoder(Protocol):
    @property
    def buf(self) -> bytes | bytearray: ...

    offset: int

    def feed(self, data: bytes, mono: int, final: bool): ...


@dataclass(frozen=True)
class JournalFormat:
    name: str
    extension: str
    decoder: Callable[[], Decoder]
    topics: tuple[str, ...]


GNSS = JournalFormat(
    "gnss",
    ".ubx",
    Stream,
    (
        "GGA",
        "GNS",
        "GSA",
        "GSV",
        "RMC",
        "VTG",
        "GST",
        "GLL",
        "ZDA",
        *("NAV-" + v for v in NAV.values() if v != "POSECEF"),
        *("MON-" + v for v in MON.values()),
    ),
)


def observe_latency(samples, field, age_ms):
    samples.setdefault(field, deque(maxlen=4096)).append(age_ms)


def percentiles(samples):
    result = {}
    for field, values in samples.items():
        sorted_values = sorted(values.copy())
        result[field] = {
            "samples": len(values),
            **{
                label: sorted_values[round(q * (len(values) - 1))]
                for label, q in (("p50", 0.50), ("p95", 0.95), ("p99", 0.99), ("max", 1.0))
            },
        }
    return result


def now():
    return datetime.now(UTC).isoformat()


def syncdir(folder):
    fd = os.open(folder, os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def save(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as f:
        f.write(json.dumps(data, allow_nan=False).encode())
        f.flush()
        os.fsync(f.fileno())
    os.replace(f.name, path)
    syncdir(path.parent)


def read(path):
    if path.is_symlink():
        raise ValueError("unsafe evidence path")
    return json.loads(path.read_bytes())


def sha(path):
    if path.is_symlink():
        raise ValueError("unexpected link")
    with path.open("rb") as f:
        return hashlib.file_digest(f, "sha256").hexdigest()


@contextmanager
def exclusive(root, fmt=GNSS):
    private_directory(root, create=True)
    lock_fd = os.open(root / "writer.lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600)
    with os.fdopen(lock_fd, "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_NB | fcntl.LOCK_EX)
        private_directory(root / "sessions", create=True)
        if any((root / (other + ".db")).exists() for other in PROTOCOLS if other != fmt.name):
            raise ValueError("recording root belongs to a different protocol")
        for child in root.glob(fmt.name + ".db*"):
            if child.is_symlink():
                raise ValueError("unsafe database")
        yield


def connect(root, fmt=GNSS):
    db = sqlite3.connect(root / (fmt.name + ".db"), timeout=0.25)
    try:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("PRAGMA synchronous=FULL")
        db.execute(
            "CREATE TABLE IF NOT EXISTS frames(session TEXT,seq INTEGER,mono INTEGER,topic TEXT,status TEXT,data TEXT,PRIMARY KEY(session,seq)) WITHOUT ROWID"
        )
        db.execute("CREATE INDEX IF NOT EXISTS by_time ON frames(session,mono)")
        return db
    except sqlite3.Error:
        db.close()
        raise


def index_bytes(root: Path, fmt: JournalFormat) -> int:
    """Budget live SQLite pages separately from free pages available for reuse."""
    path = root / f"{fmt.name}.db"
    if not path.exists():
        return 0
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, timeout=0.1)) as conn:
        used = conn.execute(
            "SELECT (page_count-freelist_count)*page_size FROM pragma_page_count, "
            "pragma_freelist_count, pragma_page_size"
        ).fetchone()[0]
    wal = path.with_name(path.name + "-wal")
    try:
        return used + wal.stat().st_size
    except FileNotFoundError:
        return used


def event(folder, kind, **kw):
    with (folder / "events.jsonl").open("a") as f:
        print(
            json.dumps({"event": kind, "host_utc": now(), "mono_ns": time.monotonic_ns(), **kw}),
            file=f,
            flush=True,
        )
        os.fdatasync(f.fileno())


def manifest(raw, interrupted=False):
    idx = raw.with_suffix(".idx")
    record = {
        "file": raw.name,
        "bytes": raw.stat().st_size,
        "sha256": sha(raw),
        "state": "INTERRUPTED" if interrupted else "SEALED",
    }
    if idx.exists():
        record["index_sha256"] = sha(idx)
        if idx.stat().st_size >= STAMP.size:
            with idx.open("rb") as fp:
                record["start_ns"] = STAMP.unpack(fp.read(STAMP.size))[2]
                fp.seek((idx.stat().st_size // STAMP.size - 1) * STAMP.size)
                record["end_ns"] = STAMP.unpack(fp.read(STAMP.size))[2]
    return record


def parts(folder, fmt=GNSS):
    return sorted([*folder.glob("*" + fmt.extension), *folder.glob("*.partial")])


def verify(folder, fmt=GNSS):
    if (folder / "summary.json").exists():
        seals = read(folder / "summary.json").get("sealed_files")
        if seals is not None and seals != {
            raw.with_suffix(".json").name: sha(raw.with_suffix(".json"))
            for raw in parts(folder, fmt)
        }:
            raise ValueError("missing or changed manifest")
    for raw in parts(folder, fmt):
        meta = read(raw.with_suffix(".json"))
        if meta != manifest(raw, meta["state"] == "INTERRUPTED"):
            raise ValueError("segment digest mismatch")
    return len(parts(folder, fmt))


class Projection:
    def __init__(self, folder, stats, fmt=GNSS, meta=None, samples=None):
        self.folder = folder
        self.stats = stats
        self.fmt = fmt
        self.meta = meta or {}
        self.samples = samples
        self.stream = fmt.decoder()
        self.base = 0
        self.epoch = -1
        self.segments: deque = deque()
        self.previous = None
        self.last = None
        self.rows: list = []
        self.counts: Counter = Counter()
        self.observed: set[str] = set()
        self.stats.update(
            messages={}, checksum_failures=0, invalid=0, indexed=0, last_committed_sequence=None
        )

    def push(self, item):
        seg, offset, wall, mono, epoch, data = item
        if self.epoch != epoch:
            if self.epoch != -1:
                self.finish()
            self.epoch = epoch
            self.stream = self.fmt.decoder()
            self.base = 0 if self.last is None else self.last[0] + self.last[1]
            self.segments.clear()
        total = self.base + self.stream.offset + len(self.stream.buf)
        if not self.segments or self.segments[-1][0] != seg:
            self.segments.append((seg, total - offset))
        if (
            self.previous is not None
            and wall
            and self.previous[0]
            and abs((wall - self.previous[0]) - (mono - self.previous[1])) > 1_000_000_000
        ):
            self.stats["host_clock_steps"] = self.stats.get("host_clock_steps", 0) + 1
            self.stats["last_clock_step_ns"] = mono
        self.previous = (wall, mono)
        self.last = (total, len(data))
        self.parse(data, wall, mono, False)

    def compact_row(self, row, status, values):
        # Capture identity and clock constants are exported from session metadata.
        compact = {
            key: row[key]
            for key in (
                "raw_segment_id",
                "raw_offset",
                "raw_length",
                "host_ns",
                "monotonic_timestamp_ns",
                "connection",
                "topic",
                "checksum_status",
            )
        }
        if "host_clock_event" in row:
            compact["host_clock_event"] = row["host_clock_event"]
        compact.update(
            data_quality=(
                "INVALID"
                if status != "OK" or values.get("invalid")
                else "UNKNOWN_FRAME"
                if values.get("unknown")
                else "OBSERVED"
            ),
            **values,
        )
        return compact

    def parse(self, data, wall, mono, final):
        for pos, size, topic, status, values in self.stream.feed(data, mono, final):
            seq = self.base + pos
            while len(self.segments) > 1 and self.segments[1][1] <= seq:
                self.segments.popleft()
            name, origin = self.segments[0]
            utc = datetime.fromtimestamp(wall / 1e9, UTC).isoformat() if wall else None
            row = {
                "sequence_number": seq,
                "raw_segment_id": name,
                "raw_offset": seq - origin,
                "raw_length": size,
                "receiver_time_validity": None,
                "timestamp_uncertainty": None,
                "host_utc": utc,
                "host_ns": wall or None,
                "monotonic_timestamp_ns": mono or None,
                "timestamp_source": "LINUX_READ" if wall else "UNKNOWN",
                "connection": self.epoch,
                "topic": topic,
                "checksum_status": status,
                **values,
            }
            if self.stats.get("last_clock_step_ns") == mono:
                row["host_clock_event"] = "CLOCK_STEP"
            if status == "OK" and not values.get("invalid") and not values.get("unknown"):
                from .observatory import sample

                measured = (
                    sample(self.fmt.name, row, values)
                    if self.fmt.name != "remoteid"
                    or self.meta.get("share_positions")
                    and self.meta.get("source") == "LINUX_BLE"
                    else None
                )
                if self.fmt.name == "mavlink" and topic == "HEARTBEAT" and utc:
                    from .link_health import Heartbeat

                    fields = values.get("observation", {}).get("values", {})
                    heartbeat = {
                        key: fields.get(key)
                        for key in ("autopilot", "base_mode", "custom_mode", "system_status")
                    } | {key: values.get(key) for key in ("system_id", "component_id")}
                    # GCS, companion and non-autopilot heartbeats are not flight-controller evidence.
                    if heartbeat["autopilot"] != 8 and heartbeat["component_id"] == 1:
                        try:
                            self.stats["pending_heartbeat"] = Heartbeat.model_validate(
                                heartbeat | {"observed_at": utc}
                            ).model_dump(mode="json")
                        except ValueError:
                            pass
                if measured is not None:
                    self.stats["pending_observation_sample"] = measured
            if self.fmt.name != "gnss":
                row = self.compact_row(row, status, values)
                if status == "OK" and self.fmt.name != "remoteid":
                    self.stats["crc_ok_frames"] = self.stats.get("crc_ok_frames", 0) + 1
                elif status == "BAD_CRC":
                    self.stats["crc_error_frames"] = self.stats.get("crc_error_frames", 0) + 1
                if status == "OK" and not values.get("invalid") and not values.get("unknown"):
                    self.stats["valid_frames"] = self.stats.get("valid_frames", 0) + 1
                    self.stats["last_observation_ns"] = mono
                    self.stats["last_observation_generation"] = self.epoch
            if self.fmt.name == "gnss" and self.meta.get("compact_index"):
                row = {
                    key: value
                    for key, value in row.items()
                    if key
                    not in {
                        "sequence_number",
                        "host_utc",
                        "timestamp_source",
                        "timestamp_uncertainty",
                    }
                }
            self.rows.append(
                (
                    self.folder.name,
                    seq,
                    mono,
                    topic,
                    status,
                    json.dumps(row, allow_nan=False, separators=(",", ":")),
                )
            )
            self.stats["checksum_failures"] += status != "OK"
            self.stats["invalid"] += bool(values.get("invalid"))
            self.counts[topic if not values.get("unknown") else "UNKNOWN"] += 1
            if status == "OK" and not values.get("invalid"):
                if not values.get("unknown"):
                    self.observed.add(topic)
                    if mono and "boot_id" in self.stats:
                        self.stats.setdefault("first_valid_frame_ns", mono)
                        # Projection receives only raw chunks whose data and timestamp index are synced.
                        self.stats.setdefault(
                            "first_valid_durable_evidence_ns", time.monotonic_ns()
                        )
                if mono and "boot_id" in self.stats:
                    prev = self.stats.setdefault("first_frame_ns", mono)
                    self.stats["max_frame_gap_s"] = max(
                        self.stats.get("max_frame_gap_s", 0),
                        (mono - self.stats.get("last_frame_ns", prev)) / 1e9,
                    )
                self.stats["last_frame_ns"] = mono
                if "valid" in values:
                    self.stats["fix_valid"] = values["valid"]
                    self.stats["fix_observed_ns"] = mono
                if values.get("valid") and "lat" in values:
                    self.stats["last_fix"] = {
                        k: row.get(k)
                        for k in (
                            "host_utc",
                            "lat",
                            "lon",
                            "msl_m",
                            "monotonic_timestamp_ns",
                            "topic",
                        )
                    }
                if "satellites_used" in values:
                    self.stats["satellites_used"] = values["satellites_used"]
            if len(self.rows) >= 4096:
                self.flush()

    def flush(self):
        self.stats["messages"] = dict(self.counts)
        supported = self.fmt.topics
        self.stats["capabilities"] = {
            "decoder": "SUPPORTED",
            "receiver_support": "UNKNOWN",
            "topics": {
                name: "OBSERVED" if name in self.observed else "NOT_OBSERVED" for name in supported
            },
        }
        if not self.rows:
            return
        with self.db:
            self.db.executemany(
                "INSERT INTO frames VALUES(?,?,?,?,?,?) ON CONFLICT(session,seq) DO UPDATE SET mono=excluded.mono,topic=excluded.topic,status=excluded.status,data=excluded.data",
                self.rows,
            )
        if self.rows[0][2] and "boot_id" in self.stats:
            self.stats["max_read_to_commit_ms"] = max(
                self.stats.get("max_read_to_commit_ms", 0),
                (time.monotonic_ns() - self.rows[0][2]) / 1e6,
            )
        if self.samples is not None and self.rows[0][2]:
            observe_latency(
                self.samples, "read_to_commit_ms", (time.monotonic_ns() - self.rows[0][2]) / 1e6
            )
        pending_sample = self.stats.pop("pending_observation_sample", None)
        if pending_sample is not None:
            self.stats["observation_sample"] = pending_sample
        if (heartbeat := self.stats.pop("pending_heartbeat", None)) is not None:
            self.stats["heartbeat"] = heartbeat
        self.stats["indexed"] += len(self.rows)
        self.stats["last_committed_sequence"] = self.rows[-1][1]
        self.stats["index_commits"] = self.stats.get("index_commits", 0) + 1
        self.rows.clear()

    def finish(self):
        if self.stream.buf:
            self.stats["partial_tail_bytes"] = len(self.stream.buf)
        if isinstance(self.stream, Stream):
            self.stats["incomplete_gsv"] = len(self.stream.cycles)
        if self.previous:
            self.parse(b"", self.previous[0], self.previous[1], True)
        self.flush()

    def worker(self, inbox, interval):
        try:
            with closing(connect(self.folder.parent.parent, self.fmt)) as self.db:
                deadline = time.monotonic() + interval
                self.stats["sqlite"] = "AVAILABLE"
                while True:
                    try:
                        item = inbox.get(timeout=max(0, deadline - time.monotonic()))
                        if item is None:
                            self.finish()
                            break
                        for record in item:
                            self.push(record)
                    except queue.Empty:
                        pass
                    if len(self.rows) >= 4096 or time.monotonic() >= deadline:
                        self.flush()
                        deadline = time.monotonic() + interval
        except Exception as exc:  # noqa: BLE001 - isolate raw acquisition from decoder failures
            self.stats.update(sqlite="DEGRADED", projection_error=type(exc).__name__)


def chunks(raw):
    idx = raw.with_suffix(".idx")
    pos = 0
    with raw.open("rb") as stream:
        if idx.exists():
            with idx.open("rb") as times:
                while len(buf := times.read(STAMP.size)) == STAMP.size:
                    offset, wall, mono, size, epoch = STAMP.unpack(buf)
                    if offset != pos or not 0 < size <= 65536:
                        break
                    data = stream.read(size)
                    if not data:
                        break
                    yield raw.stem, pos, wall, mono, epoch, data
                    pos += len(data)
        while data := stream.read(65536):
            yield raw.stem, pos, 0, 0, 0, data
            pos += len(data)


def recover(root, force=False, fmt=GNSS):
    results = {}
    try:
        with closing(connect(root, fmt)) as db:
            if db.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
                raise sqlite3.DatabaseError("integrity")
            for folder in sorted((root / "sessions").glob("session-*")):
                if folder.is_symlink() or not folder.is_dir():
                    continue
                try:
                    summary = folder / "summary.json"
                    if (
                        not force
                        and summary.exists()
                        and read(summary).get("state") in ("SEALED", "RECOVERED")
                        and db.execute(
                            "SELECT COUNT(*) FROM frames WHERE session=?", (folder.name,)
                        ).fetchone()[0]
                        == read(summary).get("indexed")
                    ):
                        continue
                    meta = read(folder / "session.json")
                    if (
                        meta["session_id"] != folder.name
                        or meta.get("protocol", "gnss") != fmt.name
                    ):
                        raise ValueError("session mismatch")
                    for raw in parts(folder, fmt):
                        if not summary.exists() and not raw.with_suffix(".json").exists():
                            save(raw.with_suffix(".json"), manifest(raw, True))
                    verify(folder, fmt)
                    stats: dict = {}
                    parser = Projection(folder, stats, fmt, meta)
                    parser.db = db
                    for raw in parts(folder, fmt):
                        for item in chunks(raw):
                            parser.push(item)
                    parser.finish()
                    results[folder.name] = "RECOVERED"
                    stats.update(
                        state="RECOVERED",
                        sealed_files={f.name: sha(f) for f in folder.glob("segment-*.json")},
                        bytes_recovered=sum(x.stat().st_size for x in parts(folder, fmt)),
                    )
                    event(folder, "REINDEXED" if summary.exists() else "INTERRUPTED", **stats)
                    if not summary.exists():
                        save(summary, stats)
                    else:
                        save(folder / "recovery.json", stats)
                except (OSError, KeyError, ValueError, TypeError, AttributeError, OverflowError):
                    results[folder.name] = "CORRUPTED"
    except sqlite3.Error:
        results["sqlite"] = "DEGRADED"
    return results


class Writer:
    def __init__(self, root, meta, settings, fmt=GNSS):
        self.root = root
        self.fmt = fmt
        self.samples: dict = {}
        self.measure = fmt.name != "gnss" or bool(settings.get("measure_latency"))
        self.folder = root / "sessions" / ("session-" + uuid4().hex)
        self.folder.mkdir(mode=0o700)
        syncdir(self.folder.parent)
        self.meta = dict(meta, session_id=self.folder.name, started_at=now(), parser_version=1)
        if settings.get("compact_index"):
            self.meta["compact_index"] = True
        save(self.folder / "session.json", self.meta)
        self.cfg = settings
        self.stats: dict = dict(
            self.meta,
            state="WAITING_DEVICE",
            sqlite="UNKNOWN",
            bytes_received=0,
            bytes_written=0,
            bytes_durable=0,
            dropped_bytes=0,
            queue_overflows=0,
            segments=0,
            projection_drops=0,
            pps="NOT_AVAILABLE",
        )
        self.q: queue.Queue = queue.Queue(8)
        self.worker = threading.Thread(
            target=Projection(
                self.folder,
                self.stats,
                fmt,
                self.meta,
                self.samples if self.measure else None,
            ).worker,
            args=(self.q, settings["commit_interval_ms"] / 1000),
            daemon=True,
        )
        self.worker.start()
        self.fp = None
        self.start = time.monotonic()
        self.due = self.start
        self.total = 0
        self.quota_snapshot_offset = 0
        self.quota_snapshot_bytes = 0
        self.pos = 0
        self.opened = self.start
        self.gap = 0
        self.pending: list = []
        self.pending_size = 0
        self.max_buffer = settings.get("max_buffer_mib", 1) * MIB
        self.sync_interval = (
            min(settings["flush_interval_ms"], settings.get("durability_interval_ms", 5000)) / 1000
        )
        self.peak = 0.0

    def apply_quota_snapshot(self, baseline: int, accepted_at_start: int):
        # Count writes accepted while the maintenance scan was running.
        self.quota_snapshot_offset = accepted_at_start
        self.quota_snapshot_bytes = baseline

    def space(self):
        free = shutil.disk_usage(self.root).free
        remaining = free - self.cfg["min_free_mib"] * MIB - self.pending_size
        if self.cfg["max_history_mib"]:
            remaining = min(
                remaining,
                self.cfg["max_history_mib"] * MIB
                - self.quota_snapshot_bytes
                - (self.total - self.quota_snapshot_offset),
            )
        rate = self.stats["bytes_written"] / max(0.001, time.monotonic() - self.start)
        self.stats.update(
            free_bytes=free,
            raw_bytes_per_hour_estimate=rate * 3600,
            raw_bytes_per_day_estimate=rate * 86400,
            remaining_s_raw_only=max(0, remaining) / rate if rate else None,
        )
        return remaining > 0

    def append(self, item):
        wall, mono, epoch, data = item
        if not self.space():
            self.stats.update(state="STORAGE_BLOCKED")
            self.stats["dropped_bytes"] += len(data)
            self.gap += 1
            return
        epoch += self.gap
        if self.fp and (
            time.monotonic() - self.opened >= self.cfg["segment_seconds"]
            or self.pos + len(data) > self.cfg["segment_max_mib"] * MIB
        ):
            self.seal()
        if not self.fp:
            self.stats["segments"] += 1
            self.raw = self.folder / f"segment-{self.stats['segments']:07}.partial"
            self.fp = self.raw.open("xb", buffering=0)
            self.idx = self.raw.with_suffix(".idx").open("xb", buffering=0)
            self.pos = 0
            self.opened = time.monotonic()
            syncdir(self.folder)
        if self.pending and self.pending_size + len(data) > self.max_buffer:
            self.sync()
        self.pending.append((self.raw.stem, self.pos, wall, mono, epoch, data))
        self.pending_size += len(data)
        self.pos += len(data)
        self.total += len(data) + STAMP.size
        deadline = mono / 1e9 + self.sync_interval
        self.due = min(self.due, deadline)
        if self.pending_size >= self.max_buffer or len(self.pending) >= 4096:
            self.sync()

    def sync(self):
        if self.fp and self.pending:
            write_start = time.monotonic_ns()
            raw = b"".join(item[5] for item in self.pending)
            index = b"".join(
                STAMP.pack(pos, wall, mono, len(data), epoch)
                for _, pos, wall, mono, epoch, data in self.pending
            )
            if self.fp.write(raw) != len(raw) or self.idx.write(index) != len(index):
                raise OSError("short journal write")
            self.stats["bytes_written"] += len(raw)
            self.stats["write_batches"] = self.stats.get("write_batches", 0) + 1
            if self.measure:
                observe_latency(self.samples, "write_ms", (time.monotonic_ns() - write_start) / 1e6)
            start = time.monotonic()
            os.fdatasync(self.fp.fileno())
            os.fdatasync(self.idx.fileno())
            latency = 1000 * (time.monotonic() - start)
            self.peak = max(self.peak, latency)
            if self.measure:
                observe_latency(self.samples, "sync_ms", latency)
                observe_latency(
                    self.samples,
                    "read_to_sync_ms",
                    (time.monotonic_ns() - self.pending[0][3]) / 1e6,
                )
            completed = time.monotonic_ns()
            age = (completed - self.pending[0][3]) / 1e6
            self.stats["max_read_to_sync_ms"] = max(self.stats.get("max_read_to_sync_ms", 0), age)
            self.stats["durability_over_5000_ms"] = self.stats.get(
                "durability_over_5000_ms", 0
            ) + sum(completed - item[3] > 5_000_000_000 for item in self.pending)
            self.stats["sync_calls"] = self.stats.get("sync_calls", 0) + 2
            self.stats.setdefault("first_durable_at", now())
            if self.stats["projection_drops"] or not self.worker.is_alive():
                self.stats["projection_drops"] += len(self.pending)
            else:
                try:
                    self.q.put_nowait(self.pending)
                except queue.Full:
                    self.stats["projection_drops"] += len(self.pending)
            self.pending = []
            self.pending_size = 0
            self.stats.update(
                bytes_durable=self.stats["bytes_written"],
                last_durable_offset=self.pos,
                last_durable_segment=self.raw.stem,
                last_durable_timestamp=now(),
                fsync_latency_ms=latency,
                peak_fsync_ms=self.peak,
            )
        self.due = time.monotonic() + self.sync_interval

    def seal(self):
        if self.fp:
            self.sync()
            self.fp.close()
            self.idx.close()
            self.fp = None
            target = self.raw.with_suffix(self.fmt.extension)
            self.raw.rename(target)
            syncdir(self.folder)
            save(target.with_suffix(".json"), manifest(target))

    def publish(self):
        s = self.stats
        s.update(
            pending_bytes=s["bytes_received"] - s["bytes_durable"] - s["dropped_bytes"],
            projection_queue=self.q.qsize(),
            buffered_bytes=self.pending_size,
            buffered_oldest_host_ns=self.pending[0][2] if self.pending else None,
            updated_ns=time.monotonic_ns(),
            observed_at=now(),
        )
        if self.measure:
            wal = self.root / (self.fmt.name + ".db-wal")
            try:
                s["wal_peak_bytes"] = max(s.get("wal_peak_bytes", 0), wal.stat().st_size)
            except FileNotFoundError:
                pass
            s["input_queue_peak_sampled"] = max(
                s.get("input_queue_peak_sampled", 0), s.get("queue", 0)
            )
        save(
            self.root / "status.json",
            {
                k: v
                for k, v in s.items()
                if k not in ("pending_observation_sample", "pending_heartbeat")
            },
        )

    def close(self, reason="STOP"):
        self.seal()
        if self.worker.is_alive():
            try:
                self.q.put(None, timeout=2)
            except queue.Full:
                self.stats["sqlite"] = "DEGRADED"
            self.worker.join(4)
        s = self.stats
        s.update(
            ended_at=now(),
            seal_reason=reason,
            state="SEALED"
            if s.get("sqlite") == "AVAILABLE"
            and not self.worker.is_alive()
            and not s["projection_drops"]
            and not s["dropped_bytes"]
            and (reason == "ROTATION" or not s.get("partial_tail_bytes"))
            else "PARTIAL",
        )
        s["sealed_files"] = {f.name: sha(f) for f in self.folder.glob("segment-*.json")}
        if s["projection_drops"]:
            s["sqlite"] = "DEGRADED"
        if self.measure:
            s["latency_ms"] = percentiles(self.samples.copy())
            s["cpu_s"] = time.process_time()
            s["rss_peak_kib"] = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
            try:
                io = Path("/proc/self/io").read_text()
                s["process_write_bytes"] = int(io.split("\nwrite_bytes: ")[1].split()[0])
            except (ValueError, IndexError, OSError):
                pass
        self.publish()
        save(self.folder / "summary.json", s)
        return s
