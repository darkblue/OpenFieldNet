"""Persist simulated video marks with source and frame time."""

import sqlalchemy as sa
from alembic import op

revision = "0005"
down_revision = "0004"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "video_landmarks",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("device_id", sa.String(48), nullable=False),
        sa.Column("created_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_video_landmarks_device_id", "video_landmarks", ["device_id"])


def downgrade():
    op.drop_table("video_landmarks")
