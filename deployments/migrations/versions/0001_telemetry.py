"""Initial event journal and atomic latest-state projection."""

import sqlalchemy as sa
from alembic import op

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "telemetry_events",
        sa.Column("message_id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(48), nullable=False),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
        sa.UniqueConstraint("device_id", "generation", "sequence"),
    )
    op.create_index("ix_events_received", "telemetry_events", ["received_at"])
    op.create_table(
        "device_state",
        sa.Column("device_id", sa.String(48), primary_key=True),
        sa.Column("generation", sa.BigInteger(), nullable=False),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("sequence", sa.BigInteger(), nullable=False),
        sa.Column(
            "message_id",
            sa.String(36),
            sa.ForeignKey("telemetry_events.message_id"),
            nullable=False,
        ),
    )


def downgrade() -> None:
    op.drop_table("device_state")
    op.drop_table("telemetry_events")
