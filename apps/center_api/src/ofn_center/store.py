from datetime import datetime
from typing import Protocol

from ofn_protocol import Sample, Telemetry
from ofn_protocol.observation import StationObservation
from sqlalchemy import (
    JSON,
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    String,
    Table,
    UniqueConstraint,
    create_engine,
    select,
)
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from .integrity import assess
from .observations import insert_observation
from .op_tables import metadata
from .risk_events import record_transition

events = Table(
    "telemetry_events",
    metadata,
    Column("message_id", String(36), primary_key=True),
    Column("device_id", String(48), nullable=False),
    Column("generation", BigInteger, nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("sequence", BigInteger, nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    Column("payload", JSON, nullable=False),
    UniqueConstraint("device_id", "generation", "sequence"),
)
latest = Table(
    "device_state",
    metadata,
    Column("device_id", String(48), primary_key=True),
    Column("generation", BigInteger, nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("sequence", BigInteger, nullable=False),
    Column("message_id", ForeignKey("telemetry_events.message_id"), nullable=False),
)


class EventStore(Protocol):
    def save(self, event: Sample, received: datetime) -> bool: ...
    def save_observation(self, observation: StationObservation) -> bool: ...
    def snapshot(self) -> list[dict]: ...


class Store:
    def __init__(self, url: str):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.upsert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert

    def save(self, event: Sample, received: datetime) -> bool:
        keys = {
            "device_id": event.device_id,
            "generation": event.generation,
            "sequence": event.sequence,
            "session_id": str(event.session_id),
            "message_id": str(event.message_id),
        }
        with self.engine.begin() as conn:
            statement = self.upsert(events).values(
                **keys, received_at=received, payload=event.model_dump(mode="json")
            )
            if not conn.execute(
                statement.on_conflict_do_nothing().returning(events.c.message_id)
            ).scalar_one_or_none():
                return False
            state = self.upsert(latest).values(**keys)
            newer = (state.excluded.generation > latest.c.generation) | (
                (state.excluded.generation == latest.c.generation)
                & (state.excluded.session_id == latest.c.session_id)
                & (state.excluded.sequence > latest.c.sequence)
            )
            projected = conn.execute(
                state.on_conflict_do_update(
                    index_elements=["device_id"],
                    set_={k: v for k, v in keys.items() if k != "device_id"},
                    where=newer,
                ).returning(latest.c.message_id)
            )
            if projected.scalar_one_or_none() and isinstance(event, Telemetry):
                prior = conn.execute(
                    select(events.c.payload)
                    .where(
                        events.c.device_id == event.device_id,
                        events.c.generation == event.generation,
                        events.c.session_id == str(event.session_id),
                        events.c.sequence < event.sequence,
                    )
                    .order_by(events.c.sequence.desc())
                    .limit(1)
                ).scalar_one_or_none()
                timestamp = received.isoformat()
                result = assess(
                    event.model_dump(mode="json") | {"received_at": timestamp},
                    prior,
                    received,
                    True,
                )
                record_transition(conn, result, event.device_id, str(event.message_id), timestamp)
        return True

    def snapshot(self, *, include_previous: bool = False) -> list[dict]:
        previous = events.alias("prior")
        statement = (
            select(events.c.payload, events.c.received_at)
            .select_from(latest.join(events))
            .order_by(latest.c.device_id)
        )
        if include_previous:
            prior = (
                select(previous.c.payload)
                .where(
                    previous.c.device_id == latest.c.device_id,
                    previous.c.generation == latest.c.generation,
                    previous.c.session_id == latest.c.session_id,
                    previous.c.sequence < latest.c.sequence,
                )
                .order_by(previous.c.sequence.desc())
                .limit(1)
                .correlate(latest)
                .scalar_subquery()
            )
            statement = statement.add_columns(prior.label("previous"))
        with self.engine.connect() as conn:
            return [
                dict(
                    **row.payload,
                    received_at=row.received_at.isoformat(),
                    **({"previous": row.previous} if include_previous else {}),
                )
                for row in conn.execute(statement)
            ]

    def save_observation(self, observation: StationObservation) -> bool:
        return insert_observation(self, observation)

    def history(self, device_id: str | None = None) -> list[dict]:
        query = (
            select(events.c.payload, events.c.received_at)
            .order_by(events.c.received_at.desc(), events.c.message_id)
            .limit(60)
        )
        if device_id:
            query = query.where(events.c.device_id == device_id)
        with self.engine.connect() as conn:
            return [
                dict(**r.payload, received_at=r.received_at.isoformat())
                for r in conn.execute(query)
            ]
