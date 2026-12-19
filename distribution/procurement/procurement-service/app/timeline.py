import re
from datetime import timezone

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from app import drafts
from app.internal_context import InternalCredentials, context_headers, positive_id, verify_context


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests")
READ_TIMELINE = "read_timeline"
ADD_COMMENT = "add_comment"
PAGE_SIZE = 50
EVENT_LABELS = {
    "draft_created": "Draft created",
    "draft_edited": "Draft edited",
    "attachment_added": "Attachment added to draft",
    "attachment_removed": "Attachment removed from draft",
    "submitted": "Submitted for review",
    "resubmitted": "Resubmitted for review",
    "comment_added": "Comment added",
    "decision_recorded": "Decision recorded",
    "handoff_requested": "Procurement handoff requested",
    "handoff_sent": "Procurement handoff accepted by SMTP",
    "email_delivery_recorded": "Email delivery attempt",
}


class CommentInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    message: str = Field(min_length=1, max_length=2000, pattern=r"^[^\x00]*$")


def timeline_access(connection, project_id, work_package_id, actor_id, request_id, may_comment):
    record = connection.execute("""
        SELECT r.requester_user_id, v.id AS revision_id, v.revision_number,
            EXISTS (SELECT 1 FROM revision_assignments a WHERE a.revision_id = v.id
                    AND a.openproject_user_id = %s) AS assigned
        FROM procurement_requests r
        LEFT JOIN LATERAL (
            SELECT id, revision_number FROM request_revisions WHERE request_id = r.id
            ORDER BY revision_number DESC LIMIT 1
        ) v ON TRUE
        WHERE r.openproject_project_id = %s AND r.openproject_work_package_id = %s AND r.id = %s
    """, (actor_id, project_id, work_package_id, request_id)).fetchone()
    if record is None or (record["revision_id"] is None and record["requester_user_id"] != actor_id):
        raise HTTPException(status_code=404, detail="Request not found")

    requester = record["requester_user_id"] == actor_id
    return record, requester, requester or (may_comment and record["assigned"])


def change_summary(details):
    before = details.get("before", {})
    after = details.get("after", {})
    before_items = before.get("items", [])
    after_items = after.get("items", [])
    return {
        "title_changed": before.get("title") != after.get("title"),
        "items_changed": before_items != after_items,
        "assignments_changed": before.get("assignments", []) != after.get("assignments", []),
        "item_count_before": len(before_items),
        "item_count_after": len(after_items),
    }


def event_response(row, revision_number):
    event_type = row["event_type"]
    details = row["details"]
    result = {
        "id": row["id"],
        "event_type": event_type,
        "label": EVENT_LABELS.get(event_type, "Procurement activity"),
        "actor_user_id": row["actor_user_id"],
        "created_at": row["created_at"].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        "revision_number": revision_number,
        "message": row["message"] if event_type in {"comment_added", "decision_recorded"} else None,
    }
    if event_type == "draft_edited":
        result["change_summary"] = change_summary(details)
    if event_type == "decision_recorded":
        result.update(stage=details.get("stage"), outcome=details.get("outcome"))
    if event_type == "email_delivery_recorded":
        result.update(stage=details.get("purpose"), outcome=details.get("outcome"))
    return result


def list_timeline(connection, project_id, work_package_id, actor_id, request_id, may_comment, before_id):
    _, requester, can_comment = timeline_access(connection, project_id, work_package_id, actor_id, request_id, may_comment)
    filters = " AND e.id < %s" if before_id is not None else ""
    params = (request_id, requester)
    if before_id is not None:
        params += (before_id,)
    rows = connection.execute(f"""
        SELECT e.id, e.event_type, e.actor_user_id, e.created_at, e.message, e.details, v.revision_number
        FROM procurement_events e LEFT JOIN request_revisions v ON v.id = e.revision_id
        WHERE e.request_id = %s AND (%s OR (
            e.event_type NOT IN ('draft_edited', 'attachment_added', 'attachment_removed')
            AND (e.event_type <> 'comment_added' OR e.revision_id IS NOT NULL)
        )) {filters}
        ORDER BY e.id DESC LIMIT %s
    """, (*params, PAGE_SIZE + 1)).fetchall()
    return {
        "events": [event_response(row, row["revision_number"]) for row in rows[:PAGE_SIZE]],
        "next_before_id": rows[PAGE_SIZE - 1]["id"] if len(rows) > PAGE_SIZE else None,
        "can_comment": can_comment,
    }


def add_comment(connection, project_id, work_package_id, actor_id, request_id, may_comment, retry_key, comment):
    locked = connection.execute("""
        SELECT id FROM procurement_requests WHERE openproject_project_id = %s
            AND openproject_work_package_id = %s AND id = %s FOR UPDATE
    """, (project_id, work_package_id, request_id)).fetchone()
    if locked is None:
        raise HTTPException(status_code=404, detail="Request not found")
    record, _, can_comment = timeline_access(connection, project_id, work_package_id, actor_id, request_id, may_comment)
    if not can_comment:
        raise HTTPException(status_code=403, detail="Only the requester and current assigned participants can comment")

    digest, receipt = drafts.find_receipt(connection, actor_id, ADD_COMMENT, retry_key,
                                          [project_id, work_package_id, request_id, comment.message])
    if receipt:
        return receipt["response_status"], receipt["response_body"]
    event = connection.execute("""
        INSERT INTO procurement_events (request_id, revision_id, actor_user_id, event_type, message)
        VALUES (%s, %s, %s, 'comment_added', %s)
        RETURNING id, event_type, actor_user_id, created_at, message, details
    """, (request_id, record["revision_id"], actor_id, comment.message)).fetchone()
    response = event_response(event, record["revision_number"])
    drafts.save_receipt(connection, actor_id, ADD_COMMENT, retry_key, request_id, digest, 201, response)
    return 201, response


def comment_permission(claims):
    may_comment = claims.get("may_comment")
    if type(may_comment) is not bool:
        raise HTTPException(status_code=401, detail="Invalid internal context")
    return may_comment


@router.get("/{procurement_request_id}/timeline", include_in_schema=False)
async def timeline(work_package_id: int, procurement_request_id: int, request: Request,
                   credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, READ_TIMELINE, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id, allow_query=True)
    may_comment = comment_permission(claims)
    before_id = None
    if request.url.query:
        match = re.fullmatch(r"before_id=([1-9][0-9]{0,18})", request.url.query)
        if not match or not positive_id(int(match[1])):
            raise HTTPException(status_code=422, detail="Invalid page cursor")
        before_id = int(match[1])
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, list_timeline,
                                     *drafts.scope(claims, work_package_id), procurement_request_id, may_comment, before_id)
    return JSONResponse(result, headers=context_headers(claims))


@router.post("/{procurement_request_id}/comments", status_code=201, include_in_schema=False)
async def comment(work_package_id: int, procurement_request_id: int, request: Request,
                  credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, ADD_COMMENT, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    may_comment = comment_permission(claims)
    retry_key, payload = await drafts.parse_command(request, claims, CommentInput)
    status, result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, add_comment,
                                            *drafts.scope(claims, work_package_id), procurement_request_id,
                                            may_comment, retry_key, payload)
    return JSONResponse(result, status_code=status, headers=context_headers(claims))
