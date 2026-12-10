"""Keep edge archive records separate from live state."""

import sqlalchemy as sa
from alembic import op

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "edge_history",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("node_id", sa.String(63), nullable=False),
        sa.Column("observed_at", sa.String(40), nullable=False),
        sa.Column("payload", sa.JSON, nullable=False),
    )
    op.create_index("ix_edge_history_node_id", "edge_history", ["node_id"])


def downgrade():
    op.drop_table("edge_history")
