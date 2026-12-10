"""Store station access, reachability, topology events and recovered health."""

import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "sitl_station_membership",
        sa.Column("station_id", sa.String(32), primary_key=True),
        sa.Column("allowed", sa.Boolean(), nullable=False),
        sa.Column("state", sa.JSON(), nullable=False),
    )
    op.create_table(
        "sitl_station_topology",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("station_id", sa.String(32), nullable=False),
        sa.Column("at", sa.String(40), nullable=False),
        sa.Column("event", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )
    op.create_table(
        "sitl_station_journal",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("station_id", sa.String(32), nullable=False),
        sa.Column("payload", sa.JSON(), nullable=False),
    )


def downgrade():
    op.drop_table("sitl_station_journal")
    op.drop_table("sitl_station_topology")
    op.drop_table("sitl_station_membership")
