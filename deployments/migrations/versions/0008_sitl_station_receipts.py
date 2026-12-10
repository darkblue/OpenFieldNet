"""Persist an event once and keep all station reception evidence."""

import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sitl_telemetry_evidence",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_table(
        "sitl_station_receipts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column(
            "event_id", sa.String(36), sa.ForeignKey("sitl_telemetry_evidence.id"), nullable=False
        ),
        sa.Column("station_id", sa.String(32), nullable=False),
        sa.Column("observed_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_index("ix_sitl_station_receipts_event_id", "sitl_station_receipts", ["event_id"])
    op.create_index("ix_sitl_station_receipts_station_id", "sitl_station_receipts", ["station_id"])


def downgrade():
    op.drop_table("sitl_station_receipts")
    op.drop_table("sitl_telemetry_evidence")
