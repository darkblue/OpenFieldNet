"""Add sealed archive catalogue, retention boundary and audit."""

from alembic import op
from ofn_center.history_catalogue import actions, archives, cutoffs

revision = "0012"
down_revision = "0011"
branch_labels = None
depends_on = None


def upgrade():
    connection = op.get_bind()
    for table in (archives, cutoffs, actions):
        table.create(connection)
    op.create_index(
        "ix_edge_history_retention", "edge_history", ["record_kind", "observed_at", "id"]
    )


def downgrade():
    op.drop_index("ix_edge_history_retention", table_name="edge_history")
    for table in (actions, cutoffs, archives):
        op.drop_table(table.name)
