"""Independent SITL capture worker, bounded archive, and live observation view."""

import logging
from collections import Counter, OrderedDict, deque
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from threading import Event, Lock, Thread
from typing import Literal
from uuid import UUID, uuid4

from ofn_mavlink.backends import PX4, SITLSource
from ofn_mavlink.frames import decode_frame, normalize
from ofn_transport import Frame, Transport
from prometheus_client import Counter as Metric
from pydantic import BaseModel, Field
from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    Index,
    Integer,
    LargeBinary,
    String,
    Table,
    delete,
    select,
)
from sqlalchemy.engine import Engine, RowMapping
from sqlalchemy.exc import SQLAlchemyError

from .op_tables import metadata

LOG = logging.getLogger(__name__)
OUTCOMES = Metric("ofn_mavlink_frames", "Center MAVLink capture outcomes", ["outcome"])
CAPACITY = 10_000
LIVE_SECONDS = 5
RATE_SECONDS = 10
DUPLICATE_SECONDS = 0.5
QUEUE_SIZE = 256
BATCH_SIZE = 32

frames = Table(
    "mavlink_frames",
    metadata,
    Column("id", BigInteger().with_variant(Integer, "sqlite"), primary_key=True),
    Column("source", String(32), nullable=False, server_default="px4-sih"),
    Column("session_id", String(36), nullable=False),
    Column("received_at", String(40), nullable=False),
    Column("message_type", String(32), nullable=False),
    Column("raw", LargeBinary, nullable=False),
    Column("header", JSON, nullable=False),
    Column("telemetry", JSON, nullable=False),
)

Index("ix_mavlink_frames_source_id", frames.c.source, frames.c.id)


class LinkStatus(BaseModel):
    session_id: UUID
    state: Literal["STARTING", "RUNNING", "STALE", "STOPPING", "STOPPED", "FAILED"]
    px4_version: str | None = Field(default=None, max_length=30)
    firmware_version: str | None = Field(default=None, max_length=30)
    capabilities: dict[str, str | bool] = Field(max_length=16)
    counts: dict[str, int] = Field(max_length=16)


def archive_row(row: RowMapping) -> dict:
    return {
        "id": row["id"],
        "source": row["source"],
        "session_id": row["session_id"],
        "type": row["message_type"],
        "received_at": row["received_at"],
        "raw_hex": row["raw"].hex(),
        **row["header"],
        "normalized": row["telemetry"],
    }


class Capture:
    def __init__(self, engine: Engine, transport: Transport | None, source: SITLSource = PX4):
        self.source = source
        self.engine = engine
        self.transport = transport
        self.queue: Queue[tuple[UUID, Frame]] = Queue(QUEUE_SIZE)
        self.stop_event = Event()
        self.lock = Lock()
        self.ready = False
        self.connection = uuid4()
        self.status: LinkStatus | None = None
        self.status_at: datetime | None = None
        self.session: str | None = None
        self.counters: Counter[str] = Counter()
        self.unique: OrderedDict[bytes, datetime] = OrderedDict()
        self.latest: dict[str, dict] = {}
        self.counts: Counter[str] = Counter()
        self.rates: deque[tuple[datetime, str]] = deque(maxlen=8192)
        self.thread = Thread(target=self.run, name="sitl-archive", daemon=True)

    def start(self) -> None:
        if self.transport:
            self.transport.start(
                [(self.source.raw_topic, 0), (self.source.status_topic, 0)],
                self.enqueue,
                self.connected,
            )
            self.thread.start()

    def stop(self) -> None:
        if self.transport:
            self.transport.stop()
            self.stop_event.set()
            self.thread.join()

    def connected(self, ready: bool) -> None:
        with self.lock:
            self.ready = ready
            self.connection = uuid4()
            self.status_at = None

    def outcome(self, result: str) -> None:
        self.counters[result] += 1
        OUTCOMES.labels(result).inc()

    def enqueue(self, frame: Frame) -> None:
        with self.lock:
            if not self.ready or frame.retained or frame.replayed:
                self.outcome("rejected")
                return
            if (
                frame.topic not in (self.source.raw_topic, self.source.status_topic)
                or len(frame.payload) > 4096
            ):
                self.outcome("rejected")
                return
            try:
                self.queue.put_nowait((self.connection, frame))
            except Full:
                self.outcome("queue_full")

    def _consume(self, frame: Frame) -> dict | None:
        try:
            if frame.topic == self.source.status_topic:
                status = LinkStatus.model_validate_json(frame.payload)
                session = str(status.session_id)
                if session != self.session:
                    self.session = session
                    self.unique.clear()
                    self.latest.clear()
                    self.counts.clear()
                    self.rates.clear()
                self.status = status
                self.status_at = frame.received_at
                return None

            if self.session is None or self.status_at is None:
                self.outcome("unknown_session")
                return None
            raw = decode_frame(frame.payload)
            if not raw.allowed:
                self.outcome("rejected")
                return None
            previous = self.unique.get(raw.raw)
            duplicate = (
                previous is not None
                and 0 <= (frame.received_at - previous).total_seconds() <= DUPLICATE_SECONDS
            )
            if not duplicate:
                self.unique[raw.raw] = frame.received_at
                self.unique.move_to_end(raw.raw)
                if len(self.unique) > 1024:
                    self.unique.popitem(last=False)
            return {
                "source": self.source.identity,
                "session_id": self.session,
                "received_at": frame.received_at.isoformat(),
                "message_type": raw.name,
                "raw": raw.raw,
                "header": {
                    "length": len(raw.raw),
                    "protocol_version": raw.version,
                    "sequence": raw.sequence,
                    "integrity": raw.integrity,
                    "duplicate": duplicate,
                    "system_id": raw.system_id,
                    "component_id": raw.component_id,
                },
                "telemetry": normalize(raw, self.source.identity),
            }
        except ValueError:
            self.outcome("parse_error")
            return None

    def run(self) -> None:
        while not self.stop_event.is_set():
            try:
                batch = [self.queue.get(timeout=0.2)]
            except Empty:
                continue
            for _ in range(BATCH_SIZE - 1):
                try:
                    batch.append(self.queue.get_nowait())
                except Empty:
                    break
            self.process(batch)

    def process(self, batch: list[tuple[UUID, Frame]]) -> None:
        with self.lock:
            generation = self.connection
            rows = [
                row
                for connection, frame in batch
                if connection == generation and (row := self._consume(frame)) is not None
            ]
        if not rows:
            return
        try:
            with self.engine.begin() as conn:
                conn.execute(frames.insert(), rows)
                # Trim by the actual retained row count, including any identity-sequence gaps.
                cutoff = conn.scalar(
                    select(frames.c.id)
                    .where(frames.c.source == self.source.identity)
                    .order_by(frames.c.id.desc())
                    .offset(CAPACITY)
                    .limit(1)
                )
                if cutoff is not None:
                    conn.execute(
                        delete(frames).where(
                            frames.c.id <= cutoff, frames.c.source == self.source.identity
                        )
                    )
        except SQLAlchemyError:
            LOG.exception("SITL archive batch failed")
            with self.lock:
                for _ in rows:
                    self.outcome("archive_error")
                self.unique.clear()
            return
        with self.lock:
            for row in rows:
                duplicate = row["header"]["duplicate"]
                self.outcome("duplicate" if duplicate else "recorded")
                if row["session_id"] != self.session or generation != self.connection:
                    continue
                name = row["message_type"]
                self.counts[name] += 1
                received = datetime.fromisoformat(row["received_at"])
                self.rates.append((received, name))
                if duplicate:
                    continue
                previous = self.latest.get(name)
                boot = row["telemetry"]["boot_ms"]
                if previous is not None:
                    previous_boot = previous["telemetry"]["boot_ms"]
                    if received < datetime.fromisoformat(previous["received_at"]):
                        continue
                    if boot is not None and previous_boot is not None and boot < previous_boot:
                        self.outcome("out_of_order")
                        continue
                self.latest[name] = row

    def summary(self, now: datetime | None = None) -> dict:
        now = now or datetime.now(UTC)
        with self.lock:
            observed = Counter(
                name for at, name in self.rates if 0 <= (now - at).total_seconds() <= RATE_SECONDS
            )
            online = (
                self.ready
                and self.status_at is not None
                and (now - self.status_at).total_seconds() <= LIVE_SECONDS
            )
            return {
                "mode": "SITL",
                "enabled": self.transport is not None,
                "source": self.source.identity,
                "session_id": self.session,
                "broker_connected": self.ready,
                "status": self.status.model_dump(mode="json") if self.status else None,
                "online": online,
                "outcomes": dict(self.counters),
                "rate_window_s": RATE_SECONDS,
                "messages": [
                    {
                        "type": name,
                        "count": self.counts[name],
                        "rate_hz": observed[name] / RATE_SECONDS,
                        **row["header"],
                        "received_at": row["received_at"],
                        "age_s": max(
                            0, (now - datetime.fromisoformat(row["received_at"])).total_seconds()
                        ),
                        "stale": not online
                        or (now - datetime.fromisoformat(row["received_at"])).total_seconds()
                        > LIVE_SECONDS,
                        "normalized": row["telemetry"],
                    }
                    for name, row in sorted(self.latest.items())
                ],
            }

    def history(self, limit: int, before: int | None = None) -> list[dict]:
        stmt = (
            select(frames)
            .where(frames.c.source == self.source.identity)
            .order_by(frames.c.id.desc())
            .limit(limit)
        )
        if before is not None:
            stmt = stmt.where(frames.c.id < before)
        with self.engine.connect() as conn:
            return [archive_row(row) for row in conn.execute(stmt).mappings()]
