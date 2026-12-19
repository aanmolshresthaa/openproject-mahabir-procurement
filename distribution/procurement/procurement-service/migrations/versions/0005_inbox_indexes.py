"""Index the actor lookups used by the procurement inbox."""

from alembic import op


revision = "0005_inbox_indexes"
down_revision = "0004_command_delivery"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index("procurement_requests_requester_idx", "procurement_requests", ["requester_user_id", "id"])
    op.create_index("revision_assignments_actor_idx", "revision_assignments", ["openproject_user_id", "revision_id"])


def downgrade():
    op.drop_index("revision_assignments_actor_idx", table_name="revision_assignments")
    op.drop_index("procurement_requests_requester_idx", table_name="procurement_requests")
