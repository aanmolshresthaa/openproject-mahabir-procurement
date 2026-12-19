"""Grant the backend read/write access to drafts and append access to history."""

from alembic import op


revision = "0003_runtime_permissions"
down_revision = "0002_request_history"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        GRANT SELECT, INSERT ON
            procurement_requests, request_items, request_assignments, request_attachments,
            procurement_events, request_revisions, revision_assignments, request_decisions
        TO procurement_app
    """)
    op.execute("""
        GRANT UPDATE ON procurement_requests, request_items, request_assignments, request_attachments
        TO procurement_app
    """)
    op.execute("GRANT DELETE ON request_items, request_assignments TO procurement_app")


def downgrade():
    op.execute("""
        REVOKE SELECT, INSERT ON
            procurement_requests, request_items, request_assignments, request_attachments,
            procurement_events, request_revisions, revision_assignments, request_decisions
        FROM procurement_app
    """)
    op.execute("""
        REVOKE UPDATE ON procurement_requests, request_items, request_assignments, request_attachments
        FROM procurement_app
    """)
    op.execute("REVOKE DELETE ON request_items, request_assignments FROM procurement_app")
