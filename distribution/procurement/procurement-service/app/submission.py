import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import drafts
from app.attachments import snapshot_attachments
from app.internal_context import InternalCredentials, context_headers, verify_context
from app.request_access import EDITABLE_STATES


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests")
SUBMIT_REQUEST = "submit_request"
REVIEW_PURPOSE = "review_required"
MAILBOX = re.compile(r"[^@\s<>,;:\x00-\x1f\x7f]+@[^@\s<>,;:\x00-\x1f\x7f]+")


class EligibleAssignment(drafts.DraftAssignment):
    email: str | None


class SubmitInput(BaseModel):
    model_config = ConfigDict(extra="forbid")

    lock_version: int = Field(strict=True, ge=1, le=2**31 - 1)
    eligible_assignments: list[EligibleAssignment] = Field(max_length=50)


def reviewer_recipients(assignments, evidence, actor_id):
    selected = {(assignment["user_id"], assignment["stage"]) for assignment in assignments}
    if {stage for _, stage in selected} != {"reviewer", "final_approver"}:
        raise HTTPException(status_code=422, detail="Assign at least one reviewer and one final approver before submitting.")

    verified = {(assignment.user_id, assignment.stage): assignment.email for assignment in evidence}
    if (set(verified) != selected or len(verified) != len(evidence)
            or any(user_id == actor_id for user_id, _ in selected)):
        raise HTTPException(status_code=422, detail="Some assignments are no longer eligible. Update the draft and try again.")

    recipients = set()
    for (user_id, stage), address in verified.items():
        if stage == "reviewer":
            address = address.strip() if address else ""
            if len(address) > 320 or not MAILBOX.fullmatch(address):
                raise HTTPException(status_code=422, detail=f"Reviewer #{user_id} needs a valid email address before submission.")
            recipients.add(address)
    return sorted(recipients)


def submit_request(connection, project_id, work_package_id, actor_id, request_id, retry_key, payload):
    # Serialize with draft edits and other submissions before reading working contents.
    row = connection.execute(f"SELECT {drafts.EDITABLE_COLUMNS} {drafts.OWNED_DRAFT} FOR UPDATE OF r",
                             (project_id, work_package_id, actor_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")

    # Fresh eligibility evidence can differ on retries, especially once the draft is frozen.
    digest, receipt = drafts.find_receipt(connection, actor_id, SUBMIT_REQUEST, retry_key,
                                          [project_id, work_package_id, request_id, payload.lock_version])
    if receipt:
        return receipt["response_status"], receipt["response_body"]
    if row["status"] not in EDITABLE_STATES:
        raise HTTPException(status_code=409, detail="This request is no longer open for submission.")
    if row["lock_version"] != payload.lock_version:
        raise HTTPException(status_code=409, detail={
            "message": "Draft changed. Reload it before submitting again.", "lock_version": row["lock_version"],
        })

    contents = connection.execute(f"""
        SELECT ({drafts.DRAFT_ITEMS}) AS items, ({drafts.DRAFT_ASSIGNMENTS}) AS assignments
        FROM procurement_requests r WHERE r.id = %s
    """, (request_id,)).fetchone()
    if not contents["items"]:
        raise HTTPException(status_code=422, detail="Add at least one item before submitting.")
    assignments = contents["assignments"] or []
    recipients = reviewer_recipients(assignments, payload.eligible_assignments, actor_id)
    detail = drafts.detail(row, contents["items"])
    snapshot = {"schema_version": 1, "title": detail["title"], "items": detail["items"],
                "estimated_total": detail["estimated_total"]}
    attachments = snapshot_attachments(connection, request_id)
    if attachments:
        snapshot["attachments"] = attachments

    revision = connection.execute("""
        INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
        SELECT %s, COALESCE(MAX(revision_number), 0) + 1, %s, %s
        FROM request_revisions WHERE request_id = %s
        RETURNING id, revision_number
    """, (request_id, Jsonb(snapshot), actor_id, request_id)).fetchone()
    connection.execute("""
        INSERT INTO revision_assignments (revision_id, openproject_user_id, stage)
        SELECT %s, openproject_user_id, stage FROM request_assignments WHERE request_id = %s
        ORDER BY id
    """, (revision["id"], request_id))
    updated = connection.execute("""
        UPDATE procurement_requests
        SET status = 'in_review', lock_version = lock_version + 1, updated_at = clock_timestamp()
        WHERE id = %s RETURNING id, status, lock_version
    """, (request_id,)).fetchone()
    revision_number = revision["revision_number"]
    event_type = "submitted" if revision_number == 1 else "resubmitted"
    event = connection.execute("""
        INSERT INTO procurement_events (request_id, revision_id, actor_user_id, event_type, details)
        VALUES (%s, %s, %s, %s, %s) RETURNING id
    """, (request_id, revision["id"], actor_id, event_type, Jsonb({"revision_number": revision_number}))).fetchone()
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO email_delivery_intents (event_id, purpose, recipient_address)
            VALUES (%s, %s, %s)
        """, [(event["id"], REVIEW_PURPOSE, address) for address in recipients])

    response = {**updated, "revision_number": revision_number, "notification_event_id": event["id"]}
    drafts.save_receipt(connection, actor_id, SUBMIT_REQUEST, retry_key, request_id, digest, 200, response)
    return 200, response


@router.post("/{procurement_request_id}/submit", include_in_schema=False)
async def submit(work_package_id: int, procurement_request_id: int, request: Request,
                 credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, SUBMIT_REQUEST, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    retry_key, payload = await drafts.parse_command(request, claims, SubmitInput)
    status, result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, submit_request,
                                            *drafts.scope(claims, work_package_id), procurement_request_id, retry_key, payload)
    return JSONResponse(result, status_code=status, headers=context_headers(claims))
