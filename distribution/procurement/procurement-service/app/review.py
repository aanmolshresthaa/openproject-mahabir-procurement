from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.concurrency import run_in_threadpool

from app import drafts
from app.internal_context import InternalCredentials, context_headers, verify_context
from app.submission import MAILBOX


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests")
READ_REVIEW = "read_review"
READ_REVISION = "read_revision"
DECIDE_REQUEST = "decide_request"
STAGES = {"in_review": "reviewer", "reviewed": "final_approver"}
NEXT_STATUS = {"reviewer": "reviewed", "final_approver": "approved"}
ACTIONS = ("approved", "changes_requested", "rejected")


class NotificationRecipient(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(strict=True, ge=1, le=2**63 - 1)
    email: str


class DecisionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    revision_number: int = Field(strict=True, ge=1, le=2**31 - 1)
    lock_version: int = Field(strict=True, ge=1, le=2**31 - 1)
    stage: Literal["reviewer", "final_approver"]
    outcome: Literal["approved", "changes_requested", "rejected"]
    reason: str | None = Field(default=None, max_length=2000, pattern=r"^[^\x00]*$")
    notification_recipients: list[NotificationRecipient] = Field(max_length=50)
    handoff_recipient: str | None = Field(default=None, max_length=320)

    @model_validator(mode="after")
    def require_reason(self):
        if self.outcome != "approved" and not self.reason:
            raise ValueError("Enter a reason for requesting changes or rejecting the request.")
        if self.handoff_recipient is not None and not MAILBOX.fullmatch(self.handoff_recipient):
            raise ValueError("Configure a valid procurement mailbox.")
        return self


def read_submitted_review(connection, project_id, work_package_id, request_id, revision_number=None):
    row = connection.execute("""
        SELECT r.id, r.requester_user_id, r.status, r.lock_version, r.title,
               revision.id AS revision_id, revision.revision_number, revision.snapshot,
               handoff.id IS NOT NULL AS handoff_prepared,
               CASE
                   WHEN r.status = 'sent' THEN 'sent'
                   WHEN handoff.id IS NULL THEN NULL
                   WHEN handoff.outcome IS NULL OR handoff.outcome = 'in_progress' THEN 'queued'
                   WHEN handoff.outcome = 'failed' AND handoff.error_code = 'smtp_retryable'
                       AND handoff.automatic AND handoff.attempt_count < 3 THEN 'retry_scheduled'
                   ELSE 'needs_attention'
               END AS handoff_state,
               COALESCE(assignments.entries, '[]'::jsonb) AS assignments
        FROM procurement_requests r
        JOIN LATERAL (
            SELECT id, revision_number, snapshot FROM request_revisions
            WHERE request_id = r.id AND revision_number = COALESCE(%s, revision_number)
            ORDER BY revision_number DESC LIMIT 1
        ) revision ON TRUE
        LEFT JOIN LATERAL (
            SELECT i.id, i.automatic, a.outcome, a.error_code, a.attempt_count
            FROM procurement_events e JOIN email_delivery_intents i ON i.event_id = e.id
            LEFT JOIN LATERAL (
                SELECT outcome, error_code, count(*) OVER () AS attempt_count
                FROM email_delivery_attempts WHERE intent_id = i.id ORDER BY id DESC LIMIT 1
            ) a ON TRUE
            WHERE e.request_id = r.id AND e.revision_id = revision.id AND i.purpose = 'procurement_handoff'
            ORDER BY i.id DESC LIMIT 1
        ) handoff ON TRUE
        LEFT JOIN LATERAL (
            SELECT jsonb_agg(jsonb_build_object(
                'id', a.id, 'user_id', a.openproject_user_id, 'stage', a.stage,
                'outcome', d.outcome, 'reason', d.reason
            ) ORDER BY a.id) AS entries
            FROM revision_assignments a
            LEFT JOIN request_decisions d ON d.revision_assignment_id = a.id
            WHERE a.revision_id = revision.id
        ) assignments ON TRUE
        WHERE r.openproject_project_id = %s AND r.openproject_work_package_id = %s AND r.id = %s
    """, (revision_number, project_id, work_package_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Submitted request not found")
    if row["snapshot"].get("schema_version") != 1:
        raise HTTPException(status_code=503, detail="Submitted request format unavailable")
    return row


def assigned_at(row, stage):
    return [assignment for assignment in row["assignments"] if assignment["stage"] == stage]


def all_approved(assignments):
    return bool(assignments) and all(assignment["outcome"] == "approved" for assignment in assignments)


def assigned_actor(row, stage, actor_id):
    return next((assignment for assignment in assigned_at(row, stage) if assignment["user_id"] == actor_id), None)


def review_detail(row, actor_id, may_decide):
    stage = STAGES.get(row["status"])
    assignment = assigned_actor(row, stage, actor_id) if stage and may_decide else None
    allowed = bool(assignment and assignment["outcome"] is None)
    if allowed and stage == "final_approver":
        allowed = all_approved(assigned_at(row, "reviewer"))
    assignments = [{key: assignment[key] for key in ("user_id", "stage", "outcome", "reason")}
                   for assignment in row["assignments"]]
    return {
        **drafts.detail(row, row["snapshot"]["items"], assignments),
        "revision_number": row["revision_number"],
        "stage": stage,
        "allowed_actions": list(ACTIONS) if allowed else [],
        "handoff_prepared": row["handoff_prepared"],
        "handoff_state": row["handoff_state"],
        "can_handoff": bool(row["status"] == "approved" and not row["handoff_prepared"] and may_decide
                            and assigned_actor(row, "final_approver", actor_id)),
    }


def load_review(connection, project_id, work_package_id, actor_id, request_id, may_decide):
    return review_detail(read_submitted_review(connection, project_id, work_package_id, request_id), actor_id, may_decide)


def load_revision(connection, project_id, work_package_id, request_id, revision_number):
    row = read_submitted_review(connection, project_id, work_package_id, request_id, revision_number)
    detail = drafts.detail(row, row["snapshot"]["items"])
    return {
        "revision_number": row["revision_number"],
        **{key: detail[key] for key in ("id", "title", "items", "estimated_total")},
    }


def notification_for(row, outcome, new_status, evidence):
    if outcome == "approved" and row["status"] == "in_review" and new_status == "reviewed":
        purpose = "final_approval_required"
        expected = {assignment["user_id"] for assignment in assigned_at(row, "final_approver")}
    elif outcome != "approved":
        purpose = "changes_requested" if outcome == "changes_requested" else "request_rejected"
        expected = {row["requester_user_id"]}
    else:
        return None, [], []

    addresses = {}
    for recipient in evidence:
        address = recipient.email.strip()
        if recipient.user_id in expected and len(address) <= 320 and MAILBOX.fullmatch(address):
            addresses[recipient.user_id] = address
    return purpose, sorted(set(addresses.values())), sorted(expected - addresses.keys())


def record_handoff(connection, request_id, revision_id, actor_id, recipient):
    event = connection.execute("""
        INSERT INTO procurement_events (request_id, revision_id, actor_user_id, event_type)
        VALUES (%s, %s, %s, 'handoff_requested') RETURNING id
    """, (request_id, revision_id, actor_id)).fetchone()
    connection.execute("""
        INSERT INTO email_delivery_intents (event_id, purpose, recipient_address)
        VALUES (%s, 'procurement_handoff', %s)
    """, (event["id"], recipient))
    return event["id"]


def decide_request(connection, project_id, work_package_id, actor_id, request_id, may_decide, retry_key, payload):
    # Share the request row lock with edits and submissions before checking its latest revision.
    locked = connection.execute("""
        SELECT id FROM procurement_requests WHERE openproject_project_id = %s
            AND openproject_work_package_id = %s AND id = %s FOR UPDATE
    """, (project_id, work_package_id, request_id)).fetchone()
    if locked is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if not may_decide:
        raise HTTPException(status_code=403, detail="You are no longer eligible to decide on this request.")

    reason = payload.reason or None
    digest, receipt = drafts.find_receipt(connection, actor_id, DECIDE_REQUEST, retry_key, [
        project_id, work_package_id, request_id, payload.revision_number, payload.lock_version,
        payload.stage, payload.outcome, reason,
    ])
    if receipt:
        return receipt["response_status"], receipt["response_body"]

    row = read_submitted_review(connection, project_id, work_package_id, request_id)
    if row["revision_number"] != payload.revision_number or row["lock_version"] != payload.lock_version:
        raise HTTPException(status_code=409, detail={
            "message": "The request changed. Reload it before deciding again.", "lock_version": row["lock_version"],
        })
    if STAGES.get(row["status"]) != payload.stage:
        raise HTTPException(status_code=409, detail="This request is no longer awaiting a decision at that stage.")
    if payload.stage == "final_approver" and not all_approved(assigned_at(row, "reviewer")):
        raise HTTPException(status_code=409, detail="All reviewers must approve this revision before final approval.")
    assignment = assigned_actor(row, payload.stage, actor_id)
    if assignment is None:
        raise HTTPException(status_code=403, detail="You are not assigned to this stage of the current revision.")
    if assignment["outcome"] is not None:
        raise HTTPException(status_code=409, detail="You have already decided at this stage of the revision.")

    connection.execute("""
        INSERT INTO request_decisions (revision_assignment_id, outcome, reason) VALUES (%s, %s, %s)
    """, (assignment["id"], payload.outcome, reason))
    assignment.update(outcome=payload.outcome, reason=reason)
    if payload.outcome == "approved":
        new_status = NEXT_STATUS[payload.stage] if all_approved(assigned_at(row, payload.stage)) else row["status"]
    else:
        new_status = payload.outcome

    purpose, addresses, missing_ids = notification_for(row, payload.outcome, new_status, payload.notification_recipients)
    updated = connection.execute("""
        UPDATE procurement_requests SET status = %s, lock_version = lock_version + 1, updated_at = clock_timestamp()
        WHERE id = %s RETURNING status, lock_version
    """, (new_status, request_id)).fetchone()
    details = {"revision_number": row["revision_number"], "stage": payload.stage, "outcome": payload.outcome}
    if missing_ids:
        details["missing_notification_user_ids"] = missing_ids
    event = connection.execute("""
        INSERT INTO procurement_events (request_id, revision_id, actor_user_id, event_type, message, details)
        VALUES (%s, %s, %s, 'decision_recorded', %s, %s) RETURNING id
    """, (request_id, row["revision_id"], actor_id, reason, Jsonb(details))).fetchone()
    if addresses:
        with connection.cursor() as cursor:
            cursor.executemany("""
                INSERT INTO email_delivery_intents (event_id, purpose, recipient_address) VALUES (%s, %s, %s)
            """, [(event["id"], purpose, address) for address in addresses])

    if new_status == "approved" and payload.handoff_recipient:
        record_handoff(connection, request_id, row["revision_id"], actor_id, payload.handoff_recipient)
        row["handoff_prepared"] = True
        row["handoff_state"] = "queued"
    response = review_detail({**row, **updated}, actor_id, may_decide)
    if addresses:
        response["notification_event_id"] = event["id"]
    drafts.save_receipt(connection, actor_id, DECIDE_REQUEST, retry_key, request_id, digest, 200, response)
    return 200, response


def decision_permission(claims):
    may_decide = claims.get("may_decide")
    if type(may_decide) is not bool:
        raise HTTPException(status_code=401, detail="Invalid internal context")
    return may_decide


@router.get("/{procurement_request_id}/review", include_in_schema=False)
async def review(work_package_id: int, procurement_request_id: int, request: Request,
                 credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, READ_REVIEW, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    may_decide = decision_permission(claims)
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, load_review,
                                     *drafts.scope(claims, work_package_id), procurement_request_id, may_decide)
    return JSONResponse(result, headers=context_headers(claims))


@router.get("/{procurement_request_id}/revisions/{revision_number}", include_in_schema=False)
async def revision(work_package_id: int, procurement_request_id: int, revision_number: int,
                   request: Request, credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, READ_REVISION, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    if not 1 <= revision_number <= 2**31 - 1:
        raise HTTPException(status_code=404, detail="Submitted revision not found")
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, load_revision,
                                     claims["project_id"], work_package_id, procurement_request_id, revision_number)
    return JSONResponse(result, headers=context_headers(claims))


@router.post("/{procurement_request_id}/decision", include_in_schema=False)
async def decide(work_package_id: int, procurement_request_id: int, request: Request,
                 credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, DECIDE_REQUEST, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    may_decide = decision_permission(claims)
    retry_key, payload = await drafts.parse_command(request, claims, DecisionInput)
    status, result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, decide_request,
                                            *drafts.scope(claims, work_package_id), procurement_request_id,
                                            may_decide, retry_key, payload)
    return JSONResponse(result, status_code=status, headers=context_headers(claims))
