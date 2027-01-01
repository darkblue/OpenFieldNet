"""Store disconnected edge observations without touching realtime state."""

import json
import logging
from datetime import datetime
from queue import Empty, Full, Queue
from threading import Event, Thread
from uuid import UUID

from ofn_edge.history import MAX_WIRE_BYTES, PREFIX, topic
from ofn_edge.link_health import LinkReport
from ofn_transport import Frame, Transport
from sqlalchemy import JSON, Column, Index, String, Table, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.engine import Engine
from sqlalchemy.exc import SQLAlchemyError

from .history_catalogue import cutoffs
from .op_tables import metadata
from .telemetry_observation import KINDS, observation_columns, utc_key

LOG = logging.getLogger(__name__)
records = Table(
    "edge_history",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("node_id", String(63), nullable=False, index=True),
    Column("observed_at", String(40), nullable=False),
    Column("payload", JSON, nullable=False),
    Column("protocol", String(12)),
    Column("collector_session", String(63)),
    Column("message_type", String(63)),
    Column("record_kind", String(24)),
)
Index(
    "ix_edge_history_observation_time",
    records.c.node_id,
    records.c.record_kind,
    records.c.protocol,
    records.c.observed_at,
    records.c.id,
)
Index(
    "ix_edge_history_observation_session",
    records.c.node_id,
    records.c.collector_session,
    records.c.message_type,
    records.c.observed_at,
    records.c.id,
)


Index("ix_edge_history_retention", records.c.record_kind, records.c.observed_at, records.c.id)


class EdgeArchive:
    def __init__(self, engine: Engine, transport: Transport):
        self.db = engine
        self.transport = transport
        self.stop_signal = Event()
        self.inbox: Queue[Frame] = Queue(maxsize=128)
        self.worker = Thread(target=self.run, daemon=True, name="edge-history")
        self.insert = sqlite_insert if engine.dialect.name == "sqlite" else pg_insert

    def offer(self, frame: Frame) -> None:
        if frame.retained or frame.replayed or len(frame.payload) > MAX_WIRE_BYTES:
            return
        try:
            self.inbox.put_nowait(frame)
        except Full:
            LOG.warning("edge_history_queue_full")

    def start(self) -> None:
        self.worker.start()

    def stop(self) -> None:
        self.stop_signal.set()
        self.worker.join()

    def persist(self, frame: Frame) -> tuple[str, str]:
        payload = json.loads(frame.payload)
        if not isinstance(payload, dict):
            raise TypeError("Expected a history record")
        node = payload["node_id"]
        if (
            not isinstance(node, str)
            or not 1 <= len(node) <= 63
            or frame.topic != topic(node, "record")
        ):
            raise ValueError("History topic mismatch")
        key = str(UUID(payload["id"]))
        UUID(payload["session_id"])
        at = datetime.fromisoformat(payload["at"])
        if at.tzinfo is None or payload["source"] not in ("MOCK", "LINUX"):
            raise ValueError("Invalid history provenance")
        if payload["kind"] not in (
            "observation",
            "session_started",
            "session_stopped",
            "backhaul_state",
            "hardware_or_network_change",
            *KINDS,
        ) or not isinstance(payload["data"], dict):
            raise ValueError("Unsupported edge event")
        columns = (
            observation_columns(payload["kind"], payload["data"])
            if payload["kind"] in KINDS
            else {}
        )
        if payload["kind"] == "observation" and "link_health" in payload["data"]:
            report = LinkReport.model_validate(payload["data"]["link_health"])
            if payload["source"] == "MOCK" and any(
                row.mode == "LINUX_SERIAL" or row.source == "MODEM_MANAGER"
                for row in report.evidence
            ):
                raise ValueError("Physical link evidence requires Linux provenance")
            columns = {"record_kind": "link_health"}
        if (
            columns.get("protocol") == "remoteid"
            and payload["data"]["source_mode"] == "LINUX_BLE"
            and payload["source"] != "LINUX"
        ):
            raise ValueError("Remote ID receiver requires Linux provenance")
        if payload["kind"] == "protocol_observation":
            at = datetime.fromisoformat(payload["data"]["host_utc"])
            if at.tzinfo is None:
                raise ValueError("Observation needs an explicit UTC offset")
        # Reject non-standard values before they reach PostgreSQL JSON.
        json.dumps(payload, allow_nan=False)
        with self.db.begin() as db:
            if payload["kind"] == "protocol_observation":
                before = db.scalar(
                    select(cutoffs.c.before).where(cutoffs.c.kind == "protocol_observation")
                )
                if before and utc_key(at) < before:
                    # Existing ACK wire format also terminates intentionally expired deliveries.
                    return node, key
            db.execute(
                self.insert(records)
                .values(
                    id=key,
                    node_id=node,
                    observed_at=utc_key(at),
                    payload=payload,
                    **columns,
                )
                .on_conflict_do_nothing()
            )
            existing = db.scalar(select(records.c.payload).where(records.c.id == key))
            if existing != payload:
                raise ValueError("Conflicting edge history ID")
        return node, key

    def summary(self, node_id: str, limit: int) -> list[dict]:
        query = (
            select(records.c.payload)
            .where(records.c.node_id == node_id)
            .order_by(records.c.observed_at.desc(), records.c.id.desc())
            .limit(limit)
        )
        with self.db.connect() as db:
            return list(db.scalars(query))

    def run(self) -> None:
        while not self.stop_signal.is_set():
            try:
                frame = self.inbox.get(timeout=0.25)
            except Empty:
                continue
            try:
                node, key = self.persist(frame)
            except (ValueError, TypeError, KeyError, AttributeError, SQLAlchemyError):
                LOG.warning("edge_history_rejected")
                continue
            self.transport.publish(topic(node, "ack"), key.encode(), qos=1)


def is_history(destination: str) -> bool:
    return destination.startswith(PREFIX + "/") and destination.endswith("/record")
