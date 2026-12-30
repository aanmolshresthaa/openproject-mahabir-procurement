from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import drafts, review
from app.internal_context import InternalCredentials, context_headers, positive_id, verify_context
from app.submission import MAILBOX


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests/{procurement_request_id}")
worker_router = APIRouter(prefix="/internal/v1/delivery")
DELIVERY_STATES = {
    "review_required": "in_review",
    "final_approval_required": "reviewed",
    "changes_requested": "changes_requested",
    "request_rejected": "rejected",
    "procurement_handoff": "approved",
}
LATEST_ATTEMPT = """
    SELECT outcome, error_code, completed_at, started_at, count(*) OVER () AS attempt_count
    FROM email_delivery_attempts WHERE intent_id = i.id ORDER BY id DESC LIMIT 1
"""
RETRY_DUE = """
    latest.outcome = 'failed' AND latest.error_code = 'smtp_retryable' AND latest.attempt_count < 3
    AND latest.completed_at <= clock_timestamp() -
        CASE WHEN latest.attempt_count = 1 THEN interval '30 seconds' ELSE interval '2 minutes' END
"""


class HandoffInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    recipient: str = Field(max_length=320)


class AttemptOutcome(BaseModel):
    model_config = ConfigDict(extra="forbid")

    outcome: Literal["accepted", "failed", "unknown", "retryable_failure"]


def lock_request(connection, project_id, work_package_id, request_id):
    row = connection.execute("""
        SELECT status FROM procurement_requests
        WHERE openproject_project_id = %s AND openproject_work_package_id = %s AND id = %s FOR UPDATE
    """, (project_id, work_package_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    return row["status"]


def prepare_handoff(connection, project_id, work_package_id, actor_id, request_id, may_decide, recipient):
    status = lock_request(connection, project_id, work_package_id, request_id)
    row = review.read_submitted_review(connection, project_id, work_package_id, request_id)
    if not may_decide or review.assigned_actor(row, "final_approver", actor_id) is None:
        raise HTTPException(status_code=403, detail="Only a current final approver can send this request")
    if status not in {"approved", "sent"}:
        raise HTTPException(status_code=409, detail="Only approved requests can be sent")

    event = connection.execute("""
        SELECT id, actor_user_id FROM procurement_events
        WHERE request_id = %s AND revision_id = %s AND event_type = 'handoff_requested'
    """, (request_id, row["revision_id"])).fetchone()
    if event is not None:
        return {"event_id": event["id"] if event["actor_user_id"] == actor_id else None, "status": status}
    if status == "sent":
        return {"event_id": None, "status": status}

    event_id = review.record_handoff(connection, request_id, row["revision_id"], actor_id, recipient)
    return {"event_id": event_id, "status": status}


def due_events(connection):
    return connection.execute(f"""
        SELECT DISTINCT e.id AS event_id, r.id AS procurement_request_id, e.actor_user_id AS actor_id,
            r.openproject_project_id AS project_id, r.openproject_work_package_id AS work_package_id
        FROM email_delivery_intents i
        JOIN procurement_events e ON e.id = i.event_id
        JOIN procurement_requests r ON r.id = e.request_id
        LEFT JOIN LATERAL ({LATEST_ATTEMPT}) latest ON TRUE
        WHERE i.automatic AND (
            (latest.outcome = 'in_progress' AND latest.started_at < clock_timestamp() - interval '15 minutes')
            OR ((latest.outcome IS NULL OR ({RETRY_DUE}))
                AND (%s::jsonb ->> i.purpose) = r.status
                AND e.revision_id = (SELECT id FROM request_revisions WHERE request_id = r.id
                                     ORDER BY revision_number DESC LIMIT 1))
        )
        ORDER BY e.id LIMIT 20
    """, (Jsonb(DELIVERY_STATES),)).fetchall()


def requisition_signoffs(connection, request_id, revision_number):
    # Read the people who acted on this specific submission. A later edit
    # to the draft or its assignments must never change a handoff document.
    rows = connection.execute("""
        SELECT v.submitted_by_user_id AS user_id, 'requester' AS stage, v.submitted_at AS recorded_at
        FROM request_revisions v WHERE v.request_id = %s AND v.revision_number = %s
        UNION ALL
        SELECT a.openproject_user_id, a.stage, d.decided_at
        FROM request_revisions v
        JOIN revision_assignments a ON a.revision_id = v.id
        JOIN request_decisions d ON d.revision_assignment_id = a.id AND d.outcome = 'approved'
        WHERE v.request_id = %s AND v.revision_number = %s
        ORDER BY recorded_at, user_id
    """, (request_id, revision_number, request_id, revision_number)).fetchall()
    return [{"stage": row["stage"], "user_id": row["user_id"],
             "date": nepal_date(row["recorded_at"])} for row in rows]


def nepal_date(timestamp):
    from datetime import timedelta, timezone

    import nepali_datetime

    local = timestamp.astimezone(timezone(timedelta(hours=5, minutes=45))).date()
    try:
        bs = nepali_datetime.date.from_datetime_date(local)
        return f"{bs.year:04d}/{bs.month:02d}/{bs.day:02d}"
    except (ValueError, OverflowError):
        return f"{local.isoformat()} AD"


def claim_event(connection, project_id, work_package_id, actor_id, request_id, event_id, retry_failed=False):
    status = lock_request(connection, project_id, work_package_id, request_id)
    event = connection.execute("""
        SELECT e.message, v.revision_number, v.snapshot, v.submitted_by_user_id,
               (SELECT jsonb_agg(jsonb_build_object('stage', a.stage, 'user_id', a.openproject_user_id)
                                 ORDER BY a.id)
                FROM revision_assignments a WHERE a.revision_id = v.id) AS assignments,
               v.revision_number = (SELECT max(revision_number) FROM request_revisions WHERE request_id = e.request_id) AS latest
        FROM procurement_events e JOIN request_revisions v ON v.id = e.revision_id
        WHERE e.id = %s AND e.request_id = %s AND e.actor_user_id = %s
    """, (event_id, request_id, actor_id)).fetchone()
    if event is None:
        raise HTTPException(status_code=404, detail="Delivery event not found")

    connection.execute("""
        WITH expired AS (
            UPDATE email_delivery_attempts a SET outcome = 'unknown', completed_at = clock_timestamp(), error_code = 'ack_missing'
            FROM email_delivery_intents i WHERE a.intent_id = i.id AND i.event_id = %s
                AND a.outcome = 'in_progress' AND a.started_at < clock_timestamp() - interval '15 minutes'
            RETURNING i.purpose, i.event_id
        )
        INSERT INTO procurement_events (request_id, revision_id, event_type, details)
        SELECT e.request_id, e.revision_id, 'email_delivery_recorded',
               jsonb_build_object('purpose', expired.purpose, 'outcome', 'unknown')
        FROM expired JOIN procurement_events e ON e.id = expired.event_id
    """, (event_id,))
    intents = connection.execute(f"""
        SELECT i.id, i.purpose, i.recipient_address, latest.outcome, i.automatic,
               ({RETRY_DUE}) AS retry_due
        FROM email_delivery_intents i
        LEFT JOIN LATERAL ({LATEST_ATTEMPT}) latest ON TRUE
        WHERE i.event_id = %s ORDER BY i.id
    """, (event_id,)).fetchall()
    attempts = []
    for intent in intents:
        eligible_retry = retry_failed and intent["automatic"] and intent["retry_due"]
        if (intent["outcome"] and not eligible_retry) or not event["latest"] or DELIVERY_STATES.get(intent["purpose"]) != status:
            continue
        if retry_failed and not intent["automatic"]:
            continue
        attempt = connection.execute("""
            INSERT INTO email_delivery_attempts (intent_id) VALUES (%s) ON CONFLICT DO NOTHING RETURNING id
        """, (intent["id"],)).fetchone()
        if attempt:
            intent["outcome"] = "in_progress"
            attempts.append({
                "id": attempt["id"], "purpose": intent["purpose"], "recipient": intent["recipient_address"],
                "revision_number": event["revision_number"], "snapshot": event["snapshot"], "reason": event["message"],
            })
    participants = [{"stage": "requester", "user_id": event["submitted_by_user_id"]}, *(event["assignments"] or [])]
    for attempt in attempts:
        attempt["participants"] = participants
        if attempt["purpose"] == "procurement_handoff":
            attempt["signoffs"] = requisition_signoffs(connection, request_id, attempt["revision_number"])
    return {"status": status, "attempts": attempts, "outcomes": [intent["outcome"] for intent in intents]}


def finish_attempt(connection, project_id, work_package_id, actor_id, request_id, attempt_id, outcome):
    status = lock_request(connection, project_id, work_package_id, request_id)
    attempt = connection.execute("""
        SELECT a.outcome, i.purpose, e.revision_id
        FROM email_delivery_attempts a
        JOIN email_delivery_intents i ON i.id = a.intent_id
        JOIN procurement_events e ON e.id = i.event_id
        WHERE a.id = %s AND e.request_id = %s AND e.actor_user_id = %s
    """, (attempt_id, request_id, actor_id)).fetchone()
    if attempt is None:
        raise HTTPException(status_code=404, detail="Delivery attempt not found")
    error_code = {"accepted": None, "failed": "smtp_failed", "unknown": "smtp_uncertain",
                  "retryable_failure": "smtp_retryable"}[outcome]
    outcome = "failed" if outcome == "retryable_failure" else outcome
    if attempt["outcome"] == outcome:
        return {"status": status, "outcome": outcome}
    if attempt["outcome"] != "in_progress":
        raise HTTPException(status_code=409, detail="Delivery attempt is already closed")

    connection.execute("""
        UPDATE email_delivery_attempts SET outcome = %s, error_code = %s, completed_at = clock_timestamp() WHERE id = %s
    """, (outcome, error_code, attempt_id))
    connection.execute("""
        INSERT INTO procurement_events (request_id, revision_id, event_type, details)
        VALUES (%s, %s, 'email_delivery_recorded', %s)
    """, (request_id, attempt["revision_id"], Jsonb({"purpose": attempt["purpose"], "outcome": outcome})))
    if outcome == "accepted" and attempt["purpose"] == "procurement_handoff":
        connection.execute("""
            UPDATE procurement_requests SET status = 'sent', lock_version = lock_version + 1, updated_at = clock_timestamp()
            WHERE id = %s
        """, (request_id,))
        connection.execute("""
            INSERT INTO procurement_events (request_id, revision_id, actor_user_id, event_type)
            VALUES (%s, %s, %s, 'handoff_sent')
        """, (request_id, attempt["revision_id"], actor_id))
        status = "sent"
    return {"status": status, "outcome": outcome}


async def delivery_command(request, credentials, operation, work_package_id, procurement_request_id, command, *args):
    claims = await verify_context(request, credentials, operation, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, command,
                                     *drafts.scope(claims, work_package_id), procurement_request_id, *args)
    return JSONResponse(result, headers=context_headers(claims))


@router.post("/handoff", include_in_schema=False)
async def handoff(work_package_id: int, procurement_request_id: int, request: Request,
                  credentials: InternalCredentials, payload: HandoffInput):
    claims = await verify_context(request, credentials, "prepare_handoff", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    if not MAILBOX.fullmatch(payload.recipient):
        raise HTTPException(status_code=422, detail="Configure a valid procurement mailbox")
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, prepare_handoff,
                                     *drafts.scope(claims, work_package_id), procurement_request_id,
                                     review.decision_permission(claims), payload.recipient)
    return JSONResponse(result, headers=context_headers(claims))


@router.post("/delivery-events/{event_id}/claim", include_in_schema=False)
async def claim(work_package_id: int, procurement_request_id: int, event_id: int, request: Request,
                credentials: InternalCredentials):
    if not positive_id(event_id):
        raise HTTPException(status_code=404, detail="Delivery event not found")
    return await delivery_command(request, credentials, "claim_delivery", work_package_id, procurement_request_id,
                                  claim_event, event_id)


@router.post("/delivery-events/{event_id}/retry-claim", include_in_schema=False)
async def retry_claim(work_package_id: int, procurement_request_id: int, event_id: int, request: Request,
                      credentials: InternalCredentials):
    if not positive_id(event_id):
        raise HTTPException(status_code=404, detail="Delivery event not found")
    return await delivery_command(request, credentials, "retry_delivery", work_package_id, procurement_request_id,
                                  claim_event, event_id, True)


@worker_router.get("/due", include_in_schema=False)
async def list_due(request: Request, credentials: InternalCredentials):
    claims = await verify_context(request, credentials, "list_due_deliveries", service_subject="delivery-worker")
    events = await run_in_threadpool(drafts.database_call, request.app.state.database_url, due_events)
    return JSONResponse({"events": events}, headers=context_headers(claims))


@router.post("/delivery-attempts/{attempt_id}/outcome", include_in_schema=False)
async def acknowledge(work_package_id: int, procurement_request_id: int, attempt_id: int, request: Request,
                      credentials: InternalCredentials, payload: AttemptOutcome):
    if not positive_id(attempt_id):
        raise HTTPException(status_code=404, detail="Delivery attempt not found")
    return await delivery_command(request, credentials, "finish_delivery", work_package_id, procurement_request_id,
                                  finish_attempt, attempt_id, payload.outcome)
