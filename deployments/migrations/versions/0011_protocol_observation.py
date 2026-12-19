"""Index observations in the existing authenticated Edge archive."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None

COLUMNS = (("protocol", 12), ("collector_session", 63), ("message_type", 63), ("record_kind", 24))
INDEXES = {
    "ix_edge_history_observation_time": ["node_id", "record_kind", "protocol", "observed_at", "id"],
    "ix_edge_history_observation_session": [
        "node_id",
        "collector_session",
        "message_type",
        "observed_at",
        "id",
    ],
}


def upgrade():
    for name, size in COLUMNS:
        op.add_column("edge_history", sa.Column(name, sa.String(size), nullable=True))
    for name, columns in INDEXES.items():
        op.create_index(name, "edge_history", columns)


def downgrade():
    for name in INDEXES:
        op.drop_index(name, table_name="edge_history")
    for name, _ in reversed(COLUMNS):
        op.drop_column("edge_history", name)
