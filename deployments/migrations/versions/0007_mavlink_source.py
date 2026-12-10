"""Separate PX4 and ArduPilot capture identities."""

import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "mavlink_frames",
        sa.Column("source", sa.String(32), nullable=False, server_default="px4-sih"),
    )
    op.create_index("ix_mavlink_frames_source_id", "mavlink_frames", ["source", "id"])


def downgrade():
    op.drop_index("ix_mavlink_frames_source_id", table_name="mavlink_frames")
    op.drop_column("mavlink_frames", "source")
