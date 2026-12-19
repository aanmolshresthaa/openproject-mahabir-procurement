"""Add command receipts and the email delivery ledger."""

from alembic import op


revision = "0004_command_delivery"
down_revision = "0003_runtime_permissions"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE command_receipts (
            actor_user_id bigint NOT NULL CHECK (actor_user_id > 0),
            command varchar(64) NOT NULL CHECK (btrim(command) <> ''),
            retry_key varchar(128) NOT NULL CHECK (btrim(retry_key) <> ''),
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            payload_sha256 text NOT NULL CHECK (payload_sha256 ~ '^[0-9a-f]{64}$'),
            response_status smallint NOT NULL CHECK (response_status BETWEEN 200 AND 599),
            response_body jsonb NOT NULL,
            created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            PRIMARY KEY (actor_user_id, command, retry_key)
        )
    """)
    op.execute("CREATE INDEX command_receipts_request_idx ON command_receipts (request_id)")
    op.execute("""
        CREATE TABLE email_delivery_intents (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            event_id bigint NOT NULL REFERENCES procurement_events (id),
            purpose varchar(64) NOT NULL CHECK (btrim(purpose) <> ''),
            recipient_address varchar(320) NOT NULL CHECK (
                recipient_address = btrim(recipient_address) AND recipient_address <> ''
            ),
            created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (event_id, purpose, recipient_address)
        )
    """)
    op.execute("""
        CREATE TABLE email_delivery_attempts (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            intent_id bigint NOT NULL REFERENCES email_delivery_intents (id),
            started_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            outcome text NOT NULL DEFAULT 'in_progress'
                CHECK (outcome IN ('in_progress', 'accepted', 'failed', 'unknown')),
            completed_at timestamptz CHECK (completed_at >= started_at),
            error_code varchar(64),
            transport_message_id text,
            CHECK ((outcome = 'in_progress') = (completed_at IS NULL))
        )
    """)
    op.execute("CREATE INDEX email_delivery_attempts_intent_idx ON email_delivery_attempts (intent_id, id)")
    op.execute("""
        CREATE UNIQUE INDEX email_delivery_attempts_active_or_accepted_idx
            ON email_delivery_attempts (intent_id)
            WHERE outcome IN ('in_progress', 'accepted')
    """)
    op.execute("""
        CREATE TRIGGER prevent_rewriting_delivery_outcome
        BEFORE UPDATE ON email_delivery_attempts
        FOR EACH ROW WHEN (OLD.outcome <> 'in_progress' OR NEW.outcome = 'in_progress')
        EXECUTE FUNCTION prevent_request_history_changes()
    """)
    op.execute("GRANT SELECT, INSERT ON command_receipts, email_delivery_intents TO procurement_app")
    op.execute("GRANT SELECT ON email_delivery_attempts TO procurement_app")
    op.execute("GRANT INSERT (intent_id) ON email_delivery_attempts TO procurement_app")
    op.execute("""
        GRANT UPDATE (outcome, completed_at, error_code, transport_message_id)
        ON email_delivery_attempts TO procurement_app
    """)


def downgrade():
    raise NotImplementedError("The command and delivery migration has no automatic data-dropping downgrade")
