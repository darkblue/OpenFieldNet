"""Explainable transitions from accepted live aircraft telemetry."""

import sqlalchemy as sa
from alembic import op

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "navigation_risk_events",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("device_id", sa.String(48), nullable=False),
        sa.Column("message_id", sa.String(36), unique=True, nullable=False),
        sa.Column("recorded_at", sa.String(40), nullable=False),
        sa.Column("signature", sa.String(512), nullable=False),
        sa.Column("assessment", sa.JSON, nullable=False),
    )
    op.create_index("ix_navigation_risk_events_device_id", "navigation_risk_events", ["device_id"])


def downgrade():
    op.drop_table("navigation_risk_events")
