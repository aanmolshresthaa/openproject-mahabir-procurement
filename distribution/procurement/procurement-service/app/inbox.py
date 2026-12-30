import re

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app import drafts
from app.internal_context import InternalCredentials, context_headers, positive_id, verify_context


router = APIRouter(prefix="/internal/v1")
LIST_INBOX_CANDIDATES = "list_inbox_candidates"
PAGE_SIZE = 100


# Submitted requests expose only their latest submitted snapshot, including
# when the requester is privately editing a revision after a change request.
SUMMARY_FIELDS = """
            CASE WHEN latest.id IS NULL THEN r.title ELSE latest.snapshot ->> 'title' END AS title,
            CASE WHEN latest.id IS NULL THEN
                COALESCE(NULLIF(btrim(r.title), ''), (
                    SELECT description FROM request_items WHERE request_id = r.id ORDER BY position LIMIT 1
                ))
            ELSE
                COALESCE(NULLIF(btrim(latest.snapshot ->> 'title'), ''), latest.snapshot -> 'items' -> 0 ->> 'description')
            END AS description,
            r.status,
            r.requester_user_id, to_char(r.updated_at AT TIME ZONE 'UTC', 'YYYY-MM-DD"T"HH24:MI:SS.MS"Z"') AS updated_at,
            COALESCE(latest.revision_number, 0) AS revision,
            CASE WHEN latest.id IS NULL THEN (
                SELECT CASE WHEN count(*) > 0 AND count(*) = count(estimated_unit_rate)
                    THEN round(sum(quantity * estimated_unit_rate), 2)::text END
                FROM request_items WHERE request_id = r.id
            ) ELSE latest.snapshot ->> 'estimated_total' END AS estimated_total,
            CASE WHEN latest.id IS NULL THEN (SELECT count(*) FROM request_items WHERE request_id = r.id)
                 ELSE jsonb_array_length(latest.snapshot -> 'items') END AS item_count,
            ARRAY(
                SELECT a.openproject_user_id FROM revision_assignments a
                LEFT JOIN request_decisions decision ON decision.revision_assignment_id = a.id
                WHERE a.revision_id = latest.id AND decision.id IS NULL
                  AND ((r.status = 'in_review' AND a.stage = 'reviewer')
                    OR (r.status = 'reviewed' AND a.stage = 'final_approver'))
                ORDER BY a.id
            ) AS pending_ids"""
LATEST_REVISION = """
    LEFT JOIN LATERAL (
        SELECT id, revision_number, snapshot FROM request_revisions WHERE request_id = r.id
        ORDER BY revision_number DESC LIMIT 1
    ) latest ON TRUE
"""


def list_inbox_candidates(connection, actor_id, before_id):
    rows = connection.execute(f"""
        WITH involved_requests AS (
            SELECT id FROM procurement_requests WHERE requester_user_id = %(actor_id)s
            UNION
            SELECT v.request_id FROM revision_assignments a
            JOIN request_revisions v ON v.id = a.revision_id
            WHERE a.openproject_user_id = %(actor_id)s
        )
        SELECT r.id, r.openproject_project_id AS project_id, r.openproject_work_package_id AS work_package_id,
            {SUMMARY_FIELDS},
            CASE WHEN r.requester_user_id = %(actor_id)s AND assignment.action IS NULL
                THEN 'requester' ELSE 'assignee' END AS relation,
            CASE
                WHEN r.requester_user_id = %(actor_id)s AND r.status = 'draft' THEN 'submit'
                WHEN r.requester_user_id = %(actor_id)s AND r.status = 'changes_requested' THEN 'revise'
                ELSE assignment.action
            END AS action
        FROM procurement_requests r
        JOIN involved_requests involved ON involved.id = r.id
        {LATEST_REVISION}
        LEFT JOIN LATERAL (
            SELECT a.id,
                CASE
                    WHEN r.status = 'in_review' AND a.stage = 'reviewer' AND d.id IS NULL THEN 'review'
                    WHEN r.status = 'reviewed' AND a.stage = 'final_approver' AND d.id IS NULL THEN 'approve'
                    WHEN r.status = 'approved' AND a.stage = 'final_approver' THEN 'handoff'
                END AS action
            FROM revision_assignments a
            LEFT JOIN request_decisions d ON d.revision_assignment_id = a.id
            WHERE a.revision_id = latest.id AND a.openproject_user_id = %(actor_id)s
            ORDER BY action NULLS LAST, a.id LIMIT 1
        ) assignment ON TRUE
        WHERE (%(before_id)s::bigint IS NULL OR r.id < %(before_id)s)
            AND (
                (r.status = 'draft' AND latest.id IS NULL AND r.requester_user_id = %(actor_id)s)
                OR (r.status IN ('changes_requested', 'in_review', 'reviewed', 'approved')
                    AND latest.id IS NOT NULL AND (r.requester_user_id = %(actor_id)s OR assignment.id IS NOT NULL))
            )
        ORDER BY r.id DESC LIMIT %(limit)s
    """, {"actor_id": actor_id, "before_id": before_id, "limit": PAGE_SIZE + 1}).fetchall()
    for row in rows[:PAGE_SIZE]:
        row["bucket"] = "action" if row["action"] else "waiting"
    return page(rows)


def page(rows):
    return {
        "requests": rows[:PAGE_SIZE],
        "next_before_id": rows[PAGE_SIZE - 1]["id"] if len(rows) > PAGE_SIZE else None,
    }


def list_project_requests(connection, actor_id, project_id, before_id):
    rows = connection.execute(f"""
        SELECT r.id, r.openproject_project_id AS project_id, r.openproject_work_package_id AS work_package_id,
            {SUMMARY_FIELDS}
        FROM procurement_requests r
        {LATEST_REVISION}
        WHERE r.openproject_project_id = %(project_id)s
          AND (%(before_id)s::bigint IS NULL OR r.id < %(before_id)s)
          AND (latest.id IS NOT NULL OR r.requester_user_id = %(actor_id)s)
        ORDER BY r.id DESC LIMIT %(limit)s
    """, {"actor_id": actor_id, "project_id": project_id, "before_id": before_id, "limit": PAGE_SIZE + 1}).fetchall()
    return page(rows)


@router.get("/inbox", include_in_schema=False)
async def inbox(request: Request, credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, LIST_INBOX_CANDIDATES, allow_query=True)
    before_id = page_cursor(request)
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, list_inbox_candidates,
                                     int(claims["sub"]), before_id)
    return JSONResponse(result, headers=context_headers(claims))


def page_cursor(request):
    before_id = None
    if request.url.query:
        match = re.fullmatch(r"before_id=([1-9][0-9]{0,18})", request.url.query)
        if not match or not positive_id(int(match[1])):
            raise HTTPException(status_code=422, detail="Invalid page cursor")
        before_id = int(match[1])
    return before_id


@router.get("/projects/{project_id}/register", include_in_schema=False)
async def project_register(project_id: int, request: Request, credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, "list_project_requests", allow_query=True)
    if not positive_id(claims.get("project_id")) or claims["project_id"] != project_id:
        raise HTTPException(status_code=401, detail="Invalid project scope")
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, list_project_requests,
                                     int(claims["sub"]), project_id, page_cursor(request))
    return JSONResponse(result, headers=context_headers(claims))
