from sqlalchemy import JSON, Column, Integer, MetaData, String, Table

metadata = MetaData()
requests = Table(
    "simulation_requests",
    metadata,
    Column("id", String(36), primary_key=True),
    Column("actor", String(64), nullable=False),
    Column("intent", JSON, nullable=False),
    Column("epoch", String(36)),
    Column("outcome", String(24), nullable=False),
)
audit = Table(
    "simulation_audit",
    metadata,
    Column("id", Integer, primary_key=True),
    Column("request_id", String(36), nullable=False, index=True),
    Column("device_id", String(16), nullable=False),
    Column("actor", String(64), nullable=False),
    Column("action", String(32), nullable=False),
    Column("at", String(40), nullable=False),
    Column("source_event_id", String(36), unique=True),
    Column("expires_at", String(40)),
    Column("outcome", String(24), nullable=False),
    Column("reason", String(80), nullable=False),
    Column("state", JSON),
)
