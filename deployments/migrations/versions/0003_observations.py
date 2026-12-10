"""Independent station observations."""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "station_observations",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("observed_at", sa.String(40), nullable=False),
        sa.Column("device_id", sa.String(48), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_station_observations_device_id", "station_observations", ["device_id"])
    op.create_index("ix_station_observations_observed_at", "station_observations", ["observed_at"])


def downgrade():
    op.drop_table("station_observations")
