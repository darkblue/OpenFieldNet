"""Station receipt archive. Acknowledge independently of every live projection."""

import logging
from queue import Empty, Full, Queue
from threading import Event, Thread

from ofn_mavlink.evidence import STATIONS, ReceptionRecord, ack_topic, receipt_topic
from ofn_transport import Frame, Transport
from sqlalchemy import JSON, Column, ForeignKey, String, Table, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .op_tables import metadata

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
        self.inbox: Queue[Frame] = Queue(512)
        self.worker = Thread(target=self.run, name="sitl-station-archive", daemon=True)
        self.insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert

    def receive(self, frame: Frame) -> None:
        if frame.topic not in {receipt_topic(station) for station in STATIONS} or (
            frame.retained or frame.replayed or len(frame.payload) > 8192
        ):
            return
        try:
            self.inbox.put_nowait(frame)
        except Full:
            LOG.warning("Station receipt queue saturated")

    def start(self) -> None:
        if self.transport:
            self.transport.start(
                [(receipt_topic(station), 1) for station in STATIONS], self.receive, lambda _: None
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
                    observed_at=record.observed_at.isoformat(),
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
        while not self.stop_event.is_set():
            try:
                frame = self.inbox.get(timeout=0.2)
            except Empty:
                continue
            try:
                record = ReceptionRecord.model_validate_json(frame.payload)
                if frame.topic != receipt_topic(record.station.station_id):
                    raise ValueError("Authenticated topic does not match station identity")
                self.persist(record)
            except (ValueError, SQLAlchemyError):
                LOG.warning("Rejected or could not persist a station receipt")
                continue
            if self.transport:
                self.transport.publish(
                    ack_topic(record.station.station_id), str(record.record_id).encode(), qos=1
                )

    def summary(self, limit: int) -> dict:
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
            entries = db.execute(
                select(station_receipts.c.payload, station_events.c.payload)
                .join(station_events)
                .order_by(station_receipts.c.observed_at.desc())
                .limit(limit)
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
