import hashlib
import json
import re
from decimal import Decimal, ROUND_HALF_UP, localcontext
from typing import Annotated, Literal

import psycopg
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, field_validator
from starlette.concurrency import run_in_threadpool

from app.internal_context import InternalCredentials, context_headers, positive_id, verify_context
from app.request_access import EDITABLE_STATES


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests")
PAGE_SIZE = 50
CREATE_DRAFT = "create_draft"
EDIT_DRAFT = "edit_draft"
TITLE = Annotated[str, StringConstraints(min_length=1, max_length=200, pattern=r"^[^\x00]*$")]
QUANTITY = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,11}(\.[0-9]{1,3})?$")]
RATE = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,12}(\.[0-9]{1,2})?$")]


class DraftItem(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    description: Annotated[str, StringConstraints(min_length=1, max_length=500, pattern=r"^[^\x00]*$")]
    quantity: QUANTITY
    unit: Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[^\x00]*$")]
    estimated_unit_rate: RATE | None = None
    note: Annotated[str, StringConstraints(max_length=2000, pattern=r"^[^\x00]*$")] | None = None

    @field_validator("quantity")
    @classmethod
    def positive_quantity(cls, value: str) -> str:
        if Decimal(value) <= 0:
            raise ValueError("Quantity must be greater than zero")
        return value


class DraftAssignment(BaseModel):
    model_config = ConfigDict(extra="forbid")

    user_id: int = Field(strict=True, ge=1, le=2**63 - 1)
    stage: Literal["reviewer", "final_approver"]


class DraftInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: TITLE | None = None
    items: list[DraftItem] = Field(min_length=1, max_length=100)
    assignments: list[DraftAssignment] = Field(default_factory=list, max_length=50)

    def command_payload(self) -> dict:
        # An older client omits assignments. Preserve both its saved selections
        # and the payload digest used for receipts before assignments existed.
        exclude = set() if "assignments" in self.model_fields_set else {"assignments"}
        return self.model_dump(exclude=exclude)


class DraftEdit(DraftInput):
    lock_version: int = Field(strict=True, ge=1, le=2**31 - 1)


REQUEST_COLUMNS = "r.id, r.requester_user_id, r.status, r.lock_version, r.title, latest.snapshot"
EDITABLE_COLUMNS = "r.id, r.requester_user_id, r.status, r.lock_version, r.title, NULL::jsonb AS snapshot"
DRAFT_ITEMS = """
    SELECT jsonb_agg(jsonb_build_object(
        'description', description, 'quantity', quantity::text, 'unit', unit,
        'estimated_unit_rate', estimated_unit_rate::text, 'note', note
    ) ORDER BY position) FROM request_items WHERE request_id = r.id
"""
DRAFT_ASSIGNMENTS = """
    SELECT jsonb_agg(jsonb_build_object('user_id', openproject_user_id, 'stage', stage) ORDER BY id)
    FROM request_assignments WHERE request_id = r.id
"""
VISIBLE_REQUESTS = """
    FROM procurement_requests r
    LEFT JOIN LATERAL (
        SELECT snapshot FROM request_revisions WHERE request_id = r.id
        ORDER BY revision_number DESC LIMIT 1
    ) latest ON TRUE
    WHERE r.openproject_project_id = %s AND r.openproject_work_package_id = %s
        AND (r.requester_user_id = %s OR latest.snapshot IS NOT NULL)
"""


def database_call(database_url, action, *args):
    try:
        with psycopg.connect(database_url, connect_timeout=3, row_factory=dict_row) as connection:
            return action(connection, *args)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Procurement storage unavailable") from None


def scope(claims, work_package_id):
    return claims["project_id"], work_package_id, int(claims["sub"])


def summary(row):
    snapshot = row["snapshot"]
    return {
        "id": row["id"],
        "requester_user_id": row["requester_user_id"],
        "title": row["title"] if snapshot is None else snapshot.get("title"),
        "status": row["status"],
        "lock_version": row["lock_version"],
    }


def detail(row, items, assignments=None):
    lines = []
    with localcontext() as context:
        context.prec = 40
        total = Decimal(0)
        complete = True
        for position, item in enumerate(items, start=1):
            quantity = Decimal(item["quantity"])
            rate = item.get("estimated_unit_rate")
            line = {"position": position, "description": item["description"], "quantity": format(quantity, ".3f"),
                    "unit": item["unit"], "estimated_unit_rate": None, "note": item.get("note")}
            if rate is None:
                complete = False
            else:
                rate = Decimal(rate)
                line["estimated_unit_rate"] = format(rate, ".2f")
                total += quantity * rate
            lines.append(line)
        estimated_total = format(total.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP), ".2f") if complete else None
    result = {**summary(row), "items": lines, "estimated_total": estimated_total}
    if assignments is not None:
        result["assignments"] = assignments
    return result


def find_receipt(connection, actor_id, command, retry_key, payload):
    payload = json.dumps(payload, sort_keys=True, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode()).hexdigest()
    lock_key = json.dumps([actor_id, command, retry_key])
    connection.execute("SELECT pg_advisory_xact_lock(hashtextextended(%s, 0))", (lock_key,))
    receipt = connection.execute("""
        SELECT payload_sha256, response_status, response_body FROM command_receipts
        WHERE actor_user_id = %s AND command = %s AND retry_key = %s
    """, (actor_id, command, retry_key)).fetchone()
    if receipt and receipt["payload_sha256"] != digest:
        raise HTTPException(status_code=409, detail="Idempotency key already used with different input")
    return digest, receipt


def save_receipt(connection, actor_id, command, retry_key, request_id, digest, status, response):
    connection.execute("""
        INSERT INTO command_receipts (actor_user_id, command, retry_key, request_id, payload_sha256, response_status, response_body)
        VALUES (%s, %s, %s, %s, %s, %s, %s)
    """, (actor_id, command, retry_key, request_id, digest, status, Jsonb(response)))


def insert_items(connection, request_id, items):
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO request_items (request_id, position, description, quantity, unit, estimated_unit_rate, note)
            VALUES (%s, %s, %s, %s, %s, %s, %s)
        """, [(request_id, position, item["description"], Decimal(item["quantity"]), item["unit"],
               Decimal(item["estimated_unit_rate"]) if item["estimated_unit_rate"] is not None else None, item["note"])
              for position, item in enumerate(items, start=1)])


def insert_assignments(connection, request_id, assignments):
    with connection.cursor() as cursor:
        cursor.executemany("""
            INSERT INTO request_assignments (request_id, openproject_user_id, stage) VALUES (%s, %s, %s)
        """, [(request_id, assignment["user_id"], assignment["stage"]) for assignment in assignments])


def create_draft(connection, project_id, work_package_id, actor_id, retry_key, draft):
    normalized = draft.command_payload()
    digest, receipt = find_receipt(connection, actor_id, CREATE_DRAFT, retry_key,
                                   [project_id, work_package_id, normalized])
    if receipt:
        return receipt["response_status"], receipt["response_body"]

    row = connection.execute("""
        INSERT INTO procurement_requests (openproject_project_id, openproject_work_package_id, requester_user_id, title)
        VALUES (%s, %s, %s, %s)
        RETURNING id, requester_user_id, title, status, lock_version, NULL::jsonb AS snapshot
    """, (project_id, work_package_id, actor_id, draft.title)).fetchone()
    items = normalized["items"]
    assignments = normalized.get("assignments", [])
    insert_items(connection, row["id"], items)
    insert_assignments(connection, row["id"], assignments)
    connection.execute("""
        INSERT INTO procurement_events (request_id, actor_user_id, event_type, details)
        VALUES (%s, %s, 'draft_created', %s)
    """, (row["id"], actor_id, Jsonb({"assignments": assignments} if assignments else {})))
    response = detail(row, items, assignments)
    save_receipt(connection, actor_id, CREATE_DRAFT, retry_key, row["id"], digest, 201, response)
    return 201, response


OWNED_DRAFT = """
    FROM procurement_requests r
    WHERE r.openproject_project_id = %s AND r.openproject_work_package_id = %s
        AND r.requester_user_id = %s AND r.id = %s
"""


def require_editable(row):
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if row["status"] not in EDITABLE_STATES:
        raise HTTPException(status_code=409, detail="Request is no longer editable")


def read_draft(connection, project_id, work_package_id, actor_id, request_id):
    row = connection.execute(f"""
        SELECT {EDITABLE_COLUMNS}, ({DRAFT_ITEMS}) AS items, ({DRAFT_ASSIGNMENTS}) AS assignments
        {OWNED_DRAFT}
    """, (project_id, work_package_id, actor_id, request_id)).fetchone()
    require_editable(row)
    result = detail(row, row["items"] or [], row["assignments"] or [])
    if row["status"] == "changes_requested":
        change = connection.execute("""
            SELECT actor_user_id, message AS reason FROM procurement_events
            WHERE request_id = %s AND event_type = 'decision_recorded'
                AND details ->> 'outcome' = 'changes_requested'
            ORDER BY id DESC LIMIT 1
        """, (request_id,)).fetchone()
        if change:
            result["change_request"] = change
    return result


def edit_draft(connection, project_id, work_package_id, actor_id, request_id, retry_key, draft):
    # Lock the working row before checking its state/version or touching line items.
    row = connection.execute(f"SELECT {EDITABLE_COLUMNS} {OWNED_DRAFT} FOR UPDATE OF r",
                             (project_id, work_package_id, actor_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")

    normalized = draft.command_payload()
    digest, receipt = find_receipt(connection, actor_id, EDIT_DRAFT, retry_key,
                                   [project_id, work_package_id, request_id, normalized])
    if receipt:
        return receipt["response_status"], receipt["response_body"]
    require_editable(row)
    if row["lock_version"] != draft.lock_version:
        raise HTTPException(status_code=409, detail={
            "message": "Draft changed. Reload it before saving again.", "lock_version": row["lock_version"],
        })

    old = connection.execute(f"""
        SELECT ({DRAFT_ITEMS}) AS items, ({DRAFT_ASSIGNMENTS}) AS assignments
        FROM procurement_requests r WHERE r.id = %s
    """, (request_id,)).fetchone()
    old_assignments = old["assignments"] or []
    previous = detail(row, old["items"] or [], old_assignments)
    updated = connection.execute(f"""
        UPDATE procurement_requests AS r
        SET title = %s, lock_version = lock_version + 1, updated_at = clock_timestamp()
        WHERE id = %s RETURNING {EDITABLE_COLUMNS}
    """, (draft.title, request_id)).fetchone()
    connection.execute("DELETE FROM request_items WHERE request_id = %s", (request_id,))
    items = normalized["items"]
    insert_items(connection, request_id, items)
    assignments = normalized.get("assignments", old_assignments)
    if assignments != old_assignments:
        connection.execute("DELETE FROM request_assignments WHERE request_id = %s", (request_id,))
        insert_assignments(connection, request_id, assignments)
    response = detail(updated, items, assignments)
    event = {"before": previous, "after": response}
    connection.execute("""
        INSERT INTO procurement_events (request_id, actor_user_id, event_type, details)
        VALUES (%s, %s, 'draft_edited', %s)
    """, (request_id, actor_id, Jsonb(event)))
    save_receipt(connection, actor_id, EDIT_DRAFT, retry_key, request_id, digest, 200, response)
    return 200, response


def list_requests(connection, project_id, work_package_id, actor_id, before_id):
    cursor_filter = " AND r.id < %s" if before_id is not None else ""
    params = (project_id, work_package_id, actor_id)
    if before_id is not None:
        params += (before_id,)
    rows = connection.execute(
        f"SELECT {REQUEST_COLUMNS} {VISIBLE_REQUESTS} {cursor_filter} ORDER BY r.id DESC LIMIT %s",
        (*params, PAGE_SIZE + 1),
    ).fetchall()
    return {"requests": [summary(row) for row in rows[:PAGE_SIZE]],
            "next_before_id": rows[PAGE_SIZE - 1]["id"] if len(rows) > PAGE_SIZE else None}


def read_request(connection, project_id, work_package_id, actor_id, request_id):
    row = connection.execute(f"""
        SELECT {REQUEST_COLUMNS}, CASE WHEN latest.snapshot IS NULL THEN ({DRAFT_ITEMS}) END AS draft_items,
            CASE WHEN latest.snapshot IS NULL THEN ({DRAFT_ASSIGNMENTS}) END AS draft_assignments
        {VISIBLE_REQUESTS} AND r.id = %s
    """, (project_id, work_package_id, actor_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Request not found")
    if row["snapshot"] is None:
        return detail(row, row["draft_items"] or [], row["draft_assignments"] or [])
    if row["snapshot"].get("schema_version") != 1:
        raise HTTPException(status_code=503, detail="Submitted request format unavailable")
    return detail(row, row["snapshot"]["items"])


async def parse_command(request, claims, model):
    retry_key = claims.get("retry_key")
    if not isinstance(retry_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", retry_key):
        raise HTTPException(status_code=422, detail="Valid idempotency key required")
    try:
        payload = model.model_validate_json(await request.body())
    except ValidationError as error:
        raise HTTPException(status_code=422, detail=error.errors(include_url=False, include_context=False, include_input=False)) from None

    return retry_key, payload


async def parse_draft_command(request, claims, model):
    retry_key, draft = await parse_command(request, claims, model)
    validate_assignments(draft.assignments, int(claims["sub"]))
    return retry_key, draft


def validate_assignments(assignments, actor_id):
    seen = set()
    errors = []
    for index, assignment in enumerate(assignments):
        key = assignment.user_id, assignment.stage
        if assignment.user_id == actor_id:
            errors.append({"loc": ["assignments", index, "user_id"], "msg": "The requester cannot be assigned to this stage"})
        elif key in seen:
            errors.append({"loc": ["assignments", index, "user_id"], "msg": "This person is already assigned to this stage"})
        seen.add(key)
    if errors:
        raise HTTPException(status_code=422, detail=errors)


@router.post("", status_code=201, include_in_schema=False)
async def create(work_package_id: int, request: Request, credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, CREATE_DRAFT, work_package_id=work_package_id)
    retry_key, draft = await parse_draft_command(request, claims, DraftInput)
    status, result = await run_in_threadpool(database_call, request.app.state.database_url, create_draft,
                                            *scope(claims, work_package_id), retry_key, draft)
    return JSONResponse(result, status_code=status, headers=context_headers(claims))


@router.get("", include_in_schema=False)
async def index(work_package_id: int, request: Request, credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, "list_requests", work_package_id=work_package_id, allow_query=True)
    before_id = None
    if request.url.query:
        match = re.fullmatch(r"before_id=([1-9][0-9]{0,18})", request.url.query)
        if not match or not positive_id(int(match[1])):
            raise HTTPException(status_code=422, detail="Invalid page cursor")
        before_id = int(match[1])
    result = await run_in_threadpool(database_call, request.app.state.database_url, list_requests,
                                     *scope(claims, work_package_id), before_id)
    return JSONResponse(result, headers=context_headers(claims))


@router.get("/{procurement_request_id}/draft", include_in_schema=False)
async def show_draft(work_package_id: int, procurement_request_id: int, request: Request,
                     credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, "read_draft", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    result = await run_in_threadpool(database_call, request.app.state.database_url, read_draft,
                                     *scope(claims, work_package_id), procurement_request_id)
    return JSONResponse(result, headers=context_headers(claims))


@router.put("/{procurement_request_id}/draft", include_in_schema=False)
async def update_draft(work_package_id: int, procurement_request_id: int, request: Request,
                       credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, EDIT_DRAFT, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    retry_key, draft = await parse_draft_command(request, claims, DraftEdit)
    status, result = await run_in_threadpool(database_call, request.app.state.database_url, edit_draft,
                                            *scope(claims, work_package_id), procurement_request_id, retry_key, draft)
    return JSONResponse(result, status_code=status, headers=context_headers(claims))


@router.get("/{procurement_request_id}", include_in_schema=False)
async def show(work_package_id: int, procurement_request_id: int, request: Request,
               credentials: InternalCredentials) -> JSONResponse:
    claims = await verify_context(request, credentials, "request_detail", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    result = await run_in_threadpool(database_call, request.app.state.database_url, read_request,
                                     *scope(claims, work_package_id), procurement_request_id)
    return JSONResponse(result, headers=context_headers(claims))
