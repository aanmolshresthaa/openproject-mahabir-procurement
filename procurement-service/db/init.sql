CREATE TYPE procurement_status AS ENUM (
  'draft',
  'in_review',
  'changes_requested',
  'reviewed',
  'approved',
  'rejected',
  'sent_to_procurement'
);

CREATE TABLE procurement_requests (
  id BIGSERIAL PRIMARY KEY,
  openproject_work_package_id BIGINT NOT NULL,
  work_package_subject TEXT NOT NULL,
  openproject_project_id BIGINT,
  requester_id BIGINT NOT NULL,
  requester_name TEXT NOT NULL,
  reviewer_id BIGINT NOT NULL,
  reviewer_name TEXT NOT NULL,
  approver_id BIGINT NOT NULL,
  approver_name TEXT NOT NULL,
  status procurement_status NOT NULL DEFAULT 'draft',
  revision INTEGER NOT NULL DEFAULT 1,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
  updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX procurement_requests_work_package_idx
  ON procurement_requests(openproject_work_package_id);

CREATE TABLE procurement_items (
  id BIGSERIAL PRIMARY KEY,
  request_id BIGINT NOT NULL REFERENCES procurement_requests(id) ON DELETE CASCADE,
  description TEXT NOT NULL,
  quantity NUMERIC(14, 3) NOT NULL CHECK (quantity > 0),
  unit TEXT NOT NULL,
  estimated_rate NUMERIC(14, 2) NOT NULL CHECK (estimated_rate >= 0),
  position INTEGER NOT NULL DEFAULT 1
);

CREATE TABLE procurement_events (
  id BIGSERIAL PRIMARY KEY,
  request_id BIGINT NOT NULL REFERENCES procurement_requests(id) ON DELETE CASCADE,
  event_type TEXT NOT NULL,
  actor_id BIGINT NOT NULL,
  actor_name TEXT NOT NULL,
  message TEXT NOT NULL,
  snapshot JSONB NOT NULL DEFAULT '{}'::jsonb,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE OR REPLACE FUNCTION prevent_procurement_event_changes()
RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
  RAISE EXCEPTION 'procurement events are immutable';
END;
$$;

CREATE TRIGGER procurement_events_no_update
BEFORE UPDATE OR DELETE ON procurement_events
FOR EACH ROW EXECUTE FUNCTION prevent_procurement_event_changes();

