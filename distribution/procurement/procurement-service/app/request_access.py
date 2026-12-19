from dataclasses import dataclass

import psycopg
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse
from starlette.concurrency import run_in_threadpool

from app.internal_context import InternalCredentials, context_headers, verify_context


router = APIRouter(prefix="/internal/v1")
EDITABLE_STATES = frozenset({"draft", "changes_requested"})


@dataclass(frozen=True)
class RequestAccess:
    project_id: int
    work_package_id: int
    requester_id: int
    status: str
    submitted: bool

    def matches_scope(self, project_id: int, work_package_id: int) -> bool:
        return self.project_id == project_id and self.work_package_id == work_package_id

    def readable_by(self, actor_id: int) -> bool:
        return self.submitted or self.requester_id == actor_id

    def editable_by(self, actor_id: int) -> bool:
        return self.requester_id == actor_id and self.status in EDITABLE_STATES


def load_request_access(connection: psycopg.Connection, request_id: int) -> RequestAccess | None:
    row = connection.execute("""
        SELECT r.openproject_project_id, r.openproject_work_package_id, r.requester_user_id, r.status,
            EXISTS (SELECT 1 FROM request_revisions v WHERE v.request_id = r.id)
        FROM procurement_requests r
        WHERE r.id = %s
    """, (request_id,)).fetchone()
    return RequestAccess(*row) if row else None


def lookup_access(database_url: str, request_id: int) -> RequestAccess | None:
    try:
        with psycopg.connect(database_url, connect_timeout=3) as connection:
            return load_request_access(connection, request_id)
    except psycopg.Error:
        raise HTTPException(status_code=503, detail="Procurement storage unavailable") from None


@router.get("/requests/{procurement_request_id}/location", include_in_schema=False)
async def request_location(
    procurement_request_id: int, request: Request, credentials: InternalCredentials,
) -> JSONResponse:
    claims = await verify_context(
        request, credentials, "resolve_request_location", procurement_request_id=procurement_request_id,
    )
    record = await run_in_threadpool(lookup_access, request.app.state.database_url, procurement_request_id)
    if record is None or not record.readable_by(int(claims["sub"])):
        raise HTTPException(status_code=404, detail="Request not found")

    return JSONResponse(
        {"project_id": record.project_id, "work_package_id": record.work_package_id},
        headers=context_headers(claims),
    )


@router.get("/work-packages/{work_package_id}/requests/{procurement_request_id}/access",
            status_code=204, include_in_schema=False)
async def request_read_access(
    work_package_id: int, procurement_request_id: int, request: Request, credentials: InternalCredentials,
) -> Response:
    claims = await verify_context(
        request, credentials, "read_request", work_package_id=work_package_id,
        procurement_request_id=procurement_request_id,
    )
    record = await run_in_threadpool(lookup_access, request.app.state.database_url, procurement_request_id)
    if not (
        record
        and record.matches_scope(claims["project_id"], work_package_id)
        and record.readable_by(int(claims["sub"]))
    ):
        raise HTTPException(status_code=404, detail="Request not found")

    return Response(status_code=204, headers=context_headers(claims))
