"""Simulation request deduplication and append-only application audit."""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "simulation_requests",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("intent", sa.JSON(), nullable=False),
        sa.Column("epoch", sa.String(36)),
        sa.Column("outcome", sa.String(24), nullable=False),
    )
    op.create_table(
        "simulation_audit",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("request_id", sa.String(36), nullable=False),
        sa.Column("device_id", sa.String(16), nullable=False),
        sa.Column("actor", sa.String(64), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("at", sa.String(40), nullable=False),
        sa.Column("source_event_id", sa.String(36), unique=True),
        sa.Column("expires_at", sa.String(40)),
        sa.Column("outcome", sa.String(24), nullable=False),
        sa.Column("reason", sa.String(80), nullable=False),
        sa.Column("state", sa.JSON()),
    )
    op.create_index("ix_simulation_audit_request_id", "simulation_audit", ["request_id"])


def downgrade():
    op.drop_table("simulation_audit")
    op.drop_table("simulation_requests")
