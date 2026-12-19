"""Create the initial procurement tables for drafts, assignments, items, events and file metadata."""

from alembic import op


revision = "0001_initial_procurement"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE procurement_requests (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            openproject_work_package_id bigint NOT NULL CHECK (openproject_work_package_id > 0),
            openproject_project_id bigint NOT NULL CHECK (openproject_project_id > 0),
            requester_user_id bigint NOT NULL CHECK (requester_user_id > 0),
            title text,
            status text NOT NULL DEFAULT 'draft' CHECK (btrim(status) <> ''),
            lock_version integer NOT NULL DEFAULT 1 CHECK (lock_version > 0),
            created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            updated_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP
        )
    """)
    op.execute("CREATE INDEX procurement_requests_work_package_idx ON procurement_requests (openproject_work_package_id)")

    op.execute("""
        CREATE TABLE request_assignments (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            openproject_user_id bigint NOT NULL CHECK (openproject_user_id > 0),
            stage text NOT NULL CHECK (stage IN ('reviewer', 'final_approver')),
            UNIQUE (request_id, stage, openproject_user_id)
        )
    """)

    op.execute("""
        CREATE TABLE request_items (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            position integer NOT NULL CHECK (position > 0),
            description text NOT NULL CHECK (btrim(description) <> ''),
            quantity numeric(14,3) NOT NULL CHECK (quantity > 0 AND quantity <> 'NaN'::numeric),
            unit text NOT NULL CHECK (btrim(unit) <> ''),
            estimated_unit_rate numeric(14,2)
                CHECK (estimated_unit_rate >= 0 AND estimated_unit_rate <> 'NaN'::numeric),
            note text,
            UNIQUE (request_id, position)
        )
    """)

    op.execute("""
        CREATE TABLE procurement_events (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            actor_user_id bigint CHECK (actor_user_id > 0),
            event_type text NOT NULL CHECK (btrim(event_type) <> ''),
            message text,
            details jsonb NOT NULL DEFAULT '{}'::jsonb CHECK (jsonb_typeof(details) = 'object'),
            created_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            CONSTRAINT comment_added_requires_actor_and_message CHECK (
                event_type <> 'comment_added' OR (
                    actor_user_id IS NOT NULL AND message IS NOT NULL AND btrim(message) <> ''
                )
            )
        )
    """)
    op.execute("CREATE INDEX procurement_events_timeline_idx ON procurement_events (request_id, id)")
    op.execute("""
        CREATE FUNCTION prevent_procurement_event_changes() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'Procurement events are append-only' USING ERRCODE = '55000';
        END;
        $$
    """)
    op.execute("""
        CREATE TRIGGER procurement_events_append_only
        BEFORE UPDATE OR DELETE OR TRUNCATE ON procurement_events
        FOR EACH STATEMENT EXECUTE FUNCTION prevent_procurement_event_changes()
    """)

    op.execute("""
        CREATE TABLE request_attachments (
            id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
            request_id bigint NOT NULL REFERENCES procurement_requests (id),
            original_filename text NOT NULL CHECK (btrim(original_filename) <> ''),
            storage_key text NOT NULL UNIQUE CHECK (btrim(storage_key) <> ''),
            media_type text NOT NULL CHECK (btrim(media_type) <> ''),
            size_bytes bigint NOT NULL CHECK (size_bytes > 0),
            sha256 text NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
            uploaded_by_user_id bigint NOT NULL CHECK (uploaded_by_user_id > 0),
            uploaded_at timestamptz NOT NULL DEFAULT CURRENT_TIMESTAMP,
            validation_status text NOT NULL DEFAULT 'pending'
                CHECK (validation_status IN ('pending', 'accepted', 'rejected')),
            removed_from_draft_at timestamptz
        )
    """)
    op.execute("CREATE INDEX request_attachments_request_idx ON request_attachments (request_id)")


def downgrade():
    raise NotImplementedError("The initial migration has no automatic data-dropping downgrade")
