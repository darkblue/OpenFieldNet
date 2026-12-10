from datetime import UTC, datetime

from ofn_protocol.observation import StationObservation
from sqlalchemy import JSON, Column, String, Table, select

from .op_tables import metadata

observations = Table(
    "station_observations",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("observed_at", String(40), nullable=False, index=True),
    Column("device_id", String(48), nullable=False, index=True),
    Column("payload", JSON, nullable=False),
)


def insert_observation(store, observation: StationObservation) -> bool:
    observation = observation.model_copy(update={"receive_timestamp": datetime.now(UTC)})
    stmt = store.upsert(observations).values(
        id=str(observation.observation_id),
        observed_at=observation.observed_at.isoformat(),
        device_id=observation.observed_device_id,
        payload=observation.model_dump(mode="json"),
    )
    with store.engine.begin() as db:
        result = db.execute(stmt.on_conflict_do_nothing().returning(observations.c.id))
        return result.scalar_one_or_none() is not None


def history(store, device: str | None = None) -> list[dict]:
    stmt = (
        select(observations.c.payload)
        .order_by(observations.c.observed_at.desc(), observations.c.id)
        .limit(60)
    )
    if device is not None:
        stmt = stmt.where(observations.c.device_id == device)
    with store.engine.connect() as db:
        return list(db.scalars(stmt))
