"""Enroll new email intents in automatic delivery without replaying old mail."""

from alembic import op


revision = "0006_automatic_delivery"
down_revision = "0005_inbox_indexes"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TABLE email_delivery_intents ADD COLUMN automatic boolean NOT NULL DEFAULT false")
    op.execute("ALTER TABLE email_delivery_intents ALTER COLUMN automatic SET DEFAULT true")
    op.execute("CREATE INDEX email_delivery_automatic_idx ON email_delivery_intents (id) WHERE automatic")


def downgrade():
    raise NotImplementedError("Downgrading would discard the distinction between legacy and automatic intents")
