"""Station receipt archive. Acknowledge independently of every live projection."""

import logging
import time
from datetime import UTC, datetime
from queue import Empty, Full, Queue
from threading import Event, Thread

from ofn_mavlink.evidence import ReceptionRecord, ack_topic
from ofn_mavlink.membership import PREFIX, STATION_FEEDS, Presence, StationNotice, station_topic
from ofn_transport import Frame, Transport
from ofn_transport.mqtt import MqttPresenceProvider
from ofn_transport.presence import PresenceEvent
from sqlalchemy import JSON, Column, ForeignKey, String, Table, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .op_tables import metadata
from .station_membership import MembershipManager

LOG = logging.getLogger(__name__)
station_events = Table(
    "sitl_telemetry_evidence",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("payload", JSON, nullable=False),
)
station_receipts = Table(
    "sitl_station_receipts",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("event_id", ForeignKey("sitl_telemetry_evidence.id"), nullable=False, index=True),
    Column("station_id", String(32), nullable=False, index=True),
    Column("observed_at", String(40), nullable=False),
    Column("payload", JSON, nullable=False),
)


class StationArchive:
    def __init__(self, engine: Engine, transport: Transport | None):
        self.engine = engine
        self.transport = transport
        self.stop_event = Event()
        self.ready = Event()
        self.membership = MembershipManager(engine)
        self.presence = MqttPresenceProvider()
        self.presence.watch(station_topic("+", "presence"), self.update_presence)
        self.inbox: Queue[Frame] = Queue(512)
        self.worker = Thread(target=self.run, name="sitl-station-archive", daemon=True)
        self.insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert

    def receive(self, frame: Frame) -> None:
        if (
            not frame.topic.startswith(PREFIX + "/")
            or frame.topic.rsplit("/", 1)[-1] not in STATION_FEEDS
            or frame.retained
            or frame.replayed
            or len(frame.payload) > 8192
        ):
            return
        try:
            self.inbox.put_nowait(frame)
        except Full:
            LOG.warning("Station receipt queue saturated")

    def start(self) -> None:
        if self.transport:
            self.transport.start(
                [(station_topic("+", feed), 1) for feed in STATION_FEEDS],
                self.receive,
                lambda active: self.ready.set() if active else self.ready.clear(),
            )
            self.worker.start()

    def stop(self) -> None:
        if self.transport:
            self.transport.stop()
            self.stop_event.set()
            self.worker.join()

    def persist(self, record: ReceptionRecord) -> None:
        event_key = str(record.event.event_id)
        # Preserve the stored event shape when repairing older journals that omit wire identifiers.
        unset_wire_ids = {
            key for key in ("system_id", "component_id") if getattr(record.event, key) is None
        }
        event = record.event.model_dump(mode="json", exclude=unset_wire_ids)
        receipt = record.model_dump(mode="json", exclude={"event"})
        with self.engine.begin() as db:
            db.execute(
                self.insert(station_events)
                .values(id=event_key, payload=event)
                .on_conflict_do_nothing()
            )
            if (
                db.scalar(select(station_events.c.payload).where(station_events.c.id == event_key))
                != event
            ):
                raise ValueError("Conflicting station event")
            receipt_key = str(record.record_id)
            db.execute(
                self.insert(station_receipts)
                .values(
                    id=receipt_key,
                    event_id=event_key,
                    station_id=record.station.station_id,
                    observed_at=record.observed_at.astimezone(UTC).isoformat(),
                    payload=receipt,
                )
                .on_conflict_do_nothing()
            )
            stored = db.execute(
                select(station_receipts.c.payload, station_receipts.c.event_id).where(
                    station_receipts.c.id == receipt_key,
                )
            ).one()
            if stored != (receipt, event_key):
                raise ValueError("Conflicting station receipt")

    def run(self) -> None:
        expiry_at = time.monotonic()
        while not self.stop_event.is_set():
            if time.monotonic() >= expiry_at:
                try:
                    self.membership.expire(datetime.now(UTC))
                except SQLAlchemyError:
                    LOG.warning("Station presence expiry unavailable")
                expiry_at = time.monotonic() + 2
            try:
                frame = self.inbox.get(timeout=0.2)
            except Empty:
                continue
            try:
                self.handle(frame)
            except (ValueError, SQLAlchemyError):
                LOG.warning("Rejected or could not persist a station message topic=%s", frame.topic)

    def handle(self, frame: Frame) -> None:
        feed = frame.topic.rsplit("/", 1)[-1]
        if feed == "presence":
            self.presence.deliver(frame)
            return

        with self.membership.lock:
            if feed == "journal":
                notice = StationNotice.model_validate_json(frame.payload)
                station, identifier = notice.station_id, notice.id
                if frame.topic != station_topic(station, feed):
                    raise ValueError("Mismatched journal identity")
                with self.engine.begin() as db:
                    if not self.membership.allowed(db, station):
                        raise ValueError("Station journal not authorized")
                    self.membership.archive(db, notice)
            else:
                record = ReceptionRecord.model_validate_json(frame.payload)
                station, identifier = record.station.station_id, record.record_id
                if frame.topic != station_topic(station, feed):
                    raise ValueError("Mismatched receipt identity")
                with self.engine.connect() as db:
                    if not self.membership.allowed(db, station):
                        raise ValueError("Station receipt not authorized")
                self.persist(record)
        if self.transport:
            self.transport.publish(ack_topic(station), str(identifier).encode(), qos=1)

    def update_presence(self, event: PresenceEvent) -> None:
        if event.payload is None:
            raise ValueError("Missing station presence payload")
        report = Presence.model_validate_json(event.payload)
        if event.key != station_topic(report.station_id, "presence"):
            raise ValueError("Mismatched presence identity")
        self.membership.apply(report, event.observed_at)

    def summary(self, limit: int, *, observed_through: datetime | None = None) -> dict:
        """Optional UTC cutoff applies only to the receipt page, never to archive totals."""
        with self.engine.connect() as db:
            counts = dict(
                db.execute(
                    select(station_receipts.c.station_id, func.count()).group_by(
                        station_receipts.c.station_id
                    )
                )
                .tuples()
                .all()
            )
            unique = db.scalar(select(func.count()).select_from(station_events))
            page = select(station_receipts.c.payload, station_events.c.payload).join(station_events)
            if observed_through is not None:
                # The transport stamps UTC. Preserve the original timestamp inside payload.
                cutoff = observed_through.astimezone(UTC).isoformat()
                page = page.where(station_receipts.c.observed_at <= cutoff)
            entries = db.execute(
                page.order_by(
                    station_receipts.c.observed_at.desc(), station_receipts.c.id.desc()
                ).limit(limit)
            )
            records = [{**row[0], "event": row[1]} for row in entries]
        return {
            "mode": "REPLAY",
            "source": "SITL",
            "enabled": self.transport is not None,
            "station_counts": counts,
            "unique_events": unique,
            "records": records,
        }
