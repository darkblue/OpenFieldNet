from collections.abc import Iterator, Sequence
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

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
from sqlalchemy.engine import Connection

from .integrity import assess
from .observations import insert_observations
from .op_tables import metadata
from .risk_events import risks, transition_values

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


SampleArrival = tuple[Sample, datetime]
ObservationArrival = tuple[StationObservation, datetime]


def distinct_groups(samples: Sequence[SampleArrival]) -> Iterator[list[SampleArrival]]:
    """Keep arrival order while presenting at most one update per SQL conflict key."""
    group: list[SampleArrival] = []
    devices: set[str] = set()
    messages: set[UUID] = set()
    for event, received in samples:
        if event.device_id in devices or event.message_id in messages:
            yield group
            group, devices, messages = [], set(), set()
        group.append((event, received))
        devices.add(event.device_id)
        messages.add(event.message_id)
    if group:
        yield group


class EventStore(Protocol):
    def save_many(self, samples: Sequence[SampleArrival]) -> list[bool]: ...
    def save_observations(self, samples: Sequence[ObservationArrival]) -> list[bool]: ...
    def snapshot(self) -> list[dict]: ...


class Store:
    def __init__(self, url: str):
        self.engine = create_engine(url, pool_pre_ping=True)
        self.upsert = sqlite_insert if self.engine.dialect.name == "sqlite" else pg_insert

    def save(self, event: Sample, received: datetime) -> bool:
        return self.save_many([(event, received)])[0]

    def save_many(self, samples: Sequence[SampleArrival]) -> list[bool]:
        if not samples:
            return []
        outcomes: list[bool] = []
        with self.engine.begin() as conn:
            for group in distinct_groups(samples):
                outcomes.extend(self._save_group(conn, group))
        return outcomes

    def _save_group(self, conn: Connection, group: list[SampleArrival]) -> Iterator[bool]:
        staged = {}
        for event, received in group:
            keys = {
                "device_id": event.device_id,
                "generation": event.generation,
                "sequence": event.sequence,
                "session_id": str(event.session_id),
                "message_id": str(event.message_id),
            }
            staged[str(event.message_id)] = (event, received, keys, event.model_dump(mode="json"))
        insert = self.upsert(events).values(
            [
                dict(keys, received_at=received, payload=payload)
                for _, received, keys, payload in staged.values()
            ]
        )
        accepted = set(conn.scalars(insert.on_conflict_do_nothing().returning(events.c.message_id)))
        if accepted:
            projected = self._project(
                conn, [keys for key, (_, _, keys, _) in staged.items() if key in accepted]
            )
            aircraft = {
                key: (received, payload)
                for key, (event, received, _, payload) in staged.items()
                if key in projected and isinstance(event, Telemetry)
            }
            if aircraft:
                self._record_risks(conn, aircraft)
        return (str(event.message_id) in accepted for event, _ in group)

    def _project(self, conn: Connection, keys: list[dict]) -> set[str]:
        state = self.upsert(latest).values(keys)
        newest = (state.excluded.generation > latest.c.generation) | (
            (state.excluded.generation == latest.c.generation)
            & (state.excluded.session_id == latest.c.session_id)
            & (state.excluded.sequence > latest.c.sequence)
        )
        return set(
            conn.scalars(
                state.on_conflict_do_update(
                    index_elements=[latest.c.device_id],
                    set_={
                        name: state.excluded[name]
                        for name in ("generation", "session_id", "sequence", "message_id")
                    },
                    where=newest,
                ).returning(latest.c.message_id)
            )
        )

    def _record_risks(self, conn: Connection, aircraft: dict[str, tuple[datetime, dict]]) -> None:
        prior = self._prior(events)
        signature = (
            select(risks.c.signature)
            .where(risks.c.device_id == events.c.device_id)
            .order_by(risks.c.id.desc())
            .limit(1)
            .correlate(events)
            .scalar_subquery()
        )
        evidence = {
            row.message_id: (row.prior, row.signature)
            for row in conn.execute(
                select(
                    events.c.message_id, prior.label("prior"), signature.label("signature")
                ).where(events.c.message_id.in_(aircraft))
            )
        }
        rows = []
        for key, (received, payload) in aircraft.items():
            previous, last_signature = evidence[key]
            timestamp = received.isoformat()
            assessment = assess(payload | {"received_at": timestamp}, previous, received, True)
            row = transition_values(
                assessment, payload["device_id"], key, timestamp, last_signature
            )
            if row is not None:
                rows.append(row)
        if rows:
            conn.execute(risks.insert(), rows)

    @staticmethod
    def _prior(current):
        previous = events.alias("prior")
        return (
            select(previous.c.payload)
            .where(
                previous.c.device_id == current.c.device_id,
                previous.c.generation == current.c.generation,
                previous.c.session_id == current.c.session_id,
                previous.c.sequence < current.c.sequence,
            )
            .order_by(previous.c.sequence.desc())
            .limit(1)
            .correlate(current)
            .scalar_subquery()
        )

    def snapshot(self, *, include_previous: bool = False) -> list[dict]:
        statement = (
            select(events.c.payload, events.c.received_at)
            .select_from(latest.join(events))
            .order_by(latest.c.device_id)
        )
        if include_previous:
            statement = statement.add_columns(self._prior(latest).label("previous"))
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
        return self.save_observations([(observation, datetime.now(UTC))])[0]

    def save_observations(self, samples: Sequence[ObservationArrival]) -> list[bool]:
        return insert_observations(self, samples)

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
