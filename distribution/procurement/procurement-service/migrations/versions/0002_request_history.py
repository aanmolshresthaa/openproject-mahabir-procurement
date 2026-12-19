"""Store submitted revisions, their frozen assignments, and decisions."""

from alembic import op


revision = "0002_request_history"
down_revision = "0001_initial_procurement"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE request_revisions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            revision_number integer NOT NULL CHECK (revision_number > 0),
            snapshot jsonb NOT NULL,
            submitted_by_user_id bigint NOT NULL CHECK (submitted_by_user_id > 0),
            submitted_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE (request_id, revision_number),
            UNIQUE (request_id, id),
            CONSTRAINT snapshot_has_version_and_items CHECK ((
                jsonb_typeof(snapshot) = 'object'
                AND jsonb_typeof(snapshot -> 'schema_version') = 'number'
                AND (snapshot ->> 'schema_version') ~ '^[1-9][0-9]*$'
                AND jsonb_typeof(snapshot -> 'items') = 'array'
            ) IS TRUE)
        )
    """)
    op.execute("""
        CREATE TABLE revision_assignments (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            revision_id bigint NOT NULL REFERENCES request_revisions (id),
            openproject_user_id bigint NOT NULL CHECK (openproject_user_id > 0),
            stage text NOT NULL CHECK (stage IN ('reviewer', 'final_approver')),
            UNIQUE (revision_id, stage, openproject_user_id)
        )
    """)
    op.execute("""
        CREATE TABLE request_decisions (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            revision_assignment_id bigint NOT NULL UNIQUE REFERENCES revision_assignments (id),
            outcome text NOT NULL CHECK (outcome IN ('approved', 'changes_requested', 'rejected')),
            reason text,
            decided_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("""
        ALTER TABLE procurement_events
        ADD COLUMN revision_id bigint,
        ADD CONSTRAINT procurement_events_request_revision_fk
            FOREIGN KEY (request_id, revision_id) REFERENCES request_revisions (request_id, id)
    """)
    op.execute("""
        CREATE FUNCTION prevent_request_history_changes() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% is append-only', TG_TABLE_NAME USING ERRCODE = '55000';
        END;
        $$
    """)
    for table in ("request_revisions", "revision_assignments", "request_decisions"):
        op.execute(f"""
            CREATE TRIGGER request_history_append_only
            BEFORE UPDATE OR DELETE OR TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION prevent_request_history_changes()
        """)


def downgrade():
    raise NotImplementedError("The revision migration has no automatic data-dropping downgrade")
