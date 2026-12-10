"""Bounded archive for passive SITL MAVLink observations."""

import sqlalchemy as sa
from alembic import op

revision = "0006"
down_revision = "0005"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "mavlink_frames",
        sa.Column("id", sa.BigInteger().with_variant(sa.Integer(), "sqlite"), primary_key=True),
        sa.Column("session_id", sa.String(36), nullable=False),
        sa.Column("received_at", sa.String(40), nullable=False),
        sa.Column("message_type", sa.String(32), nullable=False),
        sa.Column("raw", sa.LargeBinary, nullable=False),
        sa.Column("header", sa.JSON, nullable=False),
        sa.Column("telemetry", sa.JSON, nullable=False),
    )


def downgrade():
    op.drop_table("mavlink_frames")
