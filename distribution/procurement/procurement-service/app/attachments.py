import hashlib
import os
import re
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from psycopg.types.json import Jsonb
from starlette.concurrency import run_in_threadpool

from app import drafts
from app.internal_context import InternalCredentials, context_headers, positive_id, verify_context


router = APIRouter(prefix="/internal/v1/work-packages/{work_package_id}/requests/{procurement_request_id}/attachments")
MAX_BYTES = 100 * 1024 * 1024
MAX_VERSION = 2**31 - 1
UPLOAD = "upload_attachment"


def attachment_root():
    root = os.environ.get("MAHABIR_ATTACHMENT_ROOT")
    if not root:
        raise HTTPException(status_code=503, detail="Attachment storage is unavailable")
    return Path(root)


def load_draft(connection, project_id, work_package_id, actor_id, request_id, *, lock=False):
    suffix = " FOR UPDATE OF r" if lock else ""
    row = connection.execute(f"SELECT {drafts.EDITABLE_COLUMNS} {drafts.OWNED_DRAFT}{suffix}",
                             (project_id, work_package_id, actor_id, request_id)).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Draft not found")
    drafts.require_editable(row)
    return row


def snapshot_attachments(connection, request_id):
    return connection.execute("""
        SELECT id, original_filename AS filename, size_bytes
        FROM request_attachments WHERE request_id = %s AND removed_from_draft_at IS NULL
            AND validation_status = 'accepted' ORDER BY id
    """, (request_id,)).fetchall()


def attachment_list(connection, project_id, work_package_id, actor_id, request_id, revision):
    if revision == "draft":
        load_draft(connection, project_id, work_package_id, actor_id, request_id)
        return snapshot_attachments(connection, request_id)
    row = connection.execute("""
        SELECT v.snapshot -> 'attachments' AS attachments
        FROM request_revisions v JOIN procurement_requests r ON r.id = v.request_id
        WHERE r.openproject_project_id = %s AND r.openproject_work_package_id = %s
            AND r.id = %s AND v.revision_number = %s
    """, (project_id, work_package_id, request_id, int(revision))).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Submitted revision not found")
    return row["attachments"] or []


def attachment_file(connection, project_id, work_package_id, actor_id, request_id, revision, attachment_id):
    files = attachment_list(connection, project_id, work_package_id, actor_id, request_id, revision)
    entry = next((item for item in files if item["id"] == attachment_id), None)
    if entry is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    row = connection.execute("""
        SELECT storage_key FROM request_attachments WHERE request_id = %s AND id = %s
    """, (request_id, attachment_id)).fetchone()
    if row is None or not re.fullmatch(r"[0-9a-f]{32}", row["storage_key"]):
        raise HTTPException(status_code=404, detail="Attachment not found")
    return row["storage_key"], entry["filename"]


def require_version(row, version):
    if row["lock_version"] != version:
        raise HTTPException(status_code=409, detail={"message": "The draft changed. Reload it before editing files.",
                                                     "lock_version": row["lock_version"]})


def update_version(connection, request_id, actor_id, attachment_id, event_type):
    row = connection.execute("""
        UPDATE procurement_requests SET lock_version = lock_version + 1, updated_at = clock_timestamp()
        WHERE id = %s RETURNING lock_version
    """, (request_id,)).fetchone()
    connection.execute("""
        INSERT INTO procurement_events (request_id, actor_user_id, event_type, details)
        VALUES (%s, %s, %s, %s)
    """, (request_id, actor_id, event_type, Jsonb({"attachment_id": attachment_id})))
    return row["lock_version"]


def persist_upload(connection, project_id, work_package_id, actor_id, request_id, version, retry_key, filename,
                   storage_key, size, sha256):
    # Resolve a committed receipt before checking the original lock version.
    row = load_draft(connection, project_id, work_package_id, actor_id, request_id, lock=True)
    digest, receipt = drafts.find_receipt(connection, actor_id, UPLOAD, retry_key,
                                          [project_id, work_package_id, request_id, version, filename, size, sha256])
    if receipt:
        return receipt["response_body"], False
    require_version(row, version)
    attachment = connection.execute("""
        INSERT INTO request_attachments (request_id, original_filename, storage_key, media_type, size_bytes, sha256,
                                         uploaded_by_user_id, validation_status)
        VALUES (%s, %s, %s, 'application/octet-stream', %s, %s, %s, 'accepted') RETURNING id
    """, (request_id, filename, storage_key, size, sha256, actor_id)).fetchone()
    next_version = update_version(connection, request_id, actor_id, attachment["id"], "attachment_added")
    result = {"id": attachment["id"], "filename": filename, "size_bytes": size, "lock_version": next_version}
    drafts.save_receipt(connection, actor_id, UPLOAD, retry_key, request_id, digest, 201, result)
    return result, True


def remove_file(connection, project_id, work_package_id, actor_id, request_id, version, attachment_id):
    row = load_draft(connection, project_id, work_package_id, actor_id, request_id, lock=True)
    require_version(row, version)
    removed = connection.execute("""
        UPDATE request_attachments SET removed_from_draft_at = clock_timestamp()
        WHERE request_id = %s AND id = %s AND removed_from_draft_at IS NULL RETURNING id
    """, (request_id, attachment_id)).fetchone()
    if removed is None:
        raise HTTPException(status_code=404, detail="Attachment not found")
    return {"lock_version": update_version(connection, request_id, actor_id, attachment_id, "attachment_removed")}


def revision_param(request):
    match = re.fullmatch(r"revision=(draft|[1-9][0-9]{0,9})", request.url.query)
    if not match or (match[1] != "draft" and int(match[1]) > MAX_VERSION):
        raise HTTPException(status_code=422, detail="Choose a draft or submitted revision")
    return match[1]


def version_claim(claims):
    version = claims.get("lock_version")
    if type(version) is not int or not 1 <= version <= MAX_VERSION:
        raise HTTPException(status_code=422, detail="A draft version is required")
    return version


@router.get("", include_in_schema=False)
async def list_files(work_package_id: int, procurement_request_id: int, request: Request, credentials: InternalCredentials):
    claims = await verify_context(request, credentials, "list_attachments", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id, allow_query=True)
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, attachment_list,
                                     *drafts.scope(claims, work_package_id), procurement_request_id, revision_param(request))
    return JSONResponse({"attachments": result}, headers=context_headers(claims))


@router.get("/{attachment_id}", include_in_schema=False)
async def download(work_package_id: int, procurement_request_id: int, attachment_id: int,
                   request: Request, credentials: InternalCredentials):
    claims = await verify_context(request, credentials, "download_attachment", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id, allow_query=True)
    if not positive_id(attachment_id):
        raise HTTPException(status_code=404, detail="Attachment not found")
    key, filename = await run_in_threadpool(drafts.database_call, request.app.state.database_url, attachment_file,
                                            *drafts.scope(claims, work_package_id), procurement_request_id,
                                            revision_param(request), attachment_id)
    path = attachment_root() / key
    if not path.is_file():
        raise HTTPException(status_code=404, detail="Attachment file unavailable")
    return FileResponse(path, filename=filename, media_type="application/octet-stream",
                        headers={**context_headers(claims), "X-Content-Type-Options": "nosniff"})


@router.post("", status_code=201, include_in_schema=False)
async def upload(work_package_id: int, procurement_request_id: int, request: Request, credentials: InternalCredentials):
    claims = await verify_context(request, credentials, UPLOAD, work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id, stream_body=True)
    filename = claims.get("filename")
    if not isinstance(filename, str) or not filename.strip() or len(filename.encode()) > 255 or re.search(r"[\\/\x00-\x1f\x7f]", filename):
        raise HTTPException(status_code=422, detail="Invalid attachment filename")
    retry_key = claims.get("retry_key")
    if not isinstance(retry_key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", retry_key):
        raise HTTPException(status_code=422, detail="A valid idempotency key is required")
    version = version_claim(claims)
    length = claims.get("size_bytes")
    if type(length) is not int or length < 1:
        raise HTTPException(status_code=422, detail="Choose a non-empty file")
    if length > MAX_BYTES:
        raise HTTPException(status_code=413, detail="Files can be up to 100 MB")
    scope = (*drafts.scope(claims, work_package_id), procurement_request_id)
    database_url = request.app.state.database_url
    await run_in_threadpool(drafts.database_call, database_url, load_draft, *scope)

    storage_key = uuid4().hex
    path = attachment_root() / storage_key
    sha256 = hashlib.sha256()
    received = 0
    delete_file = True
    try:
        with path.open("xb") as target:
            async for chunk in request.stream():
                received += len(chunk)
                if received > length:
                    raise HTTPException(status_code=413, detail="Attachment exceeds its declared size")
                sha256.update(chunk)
                await run_in_threadpool(target.write, chunk)
        if received != length or sha256.hexdigest() != claims["body_sha256"]:
            raise HTTPException(status_code=422, detail="Attachment bytes did not match the signed upload")

        # On an uncertain commit retain the blob so a committed row remains downloadable.
        delete_file = False
        try:
            result, used = await run_in_threadpool(drafts.database_call, database_url, persist_upload, *scope,
                                                   version, retry_key, filename, storage_key, received, sha256.hexdigest())
        except HTTPException as error:
            delete_file = error.status_code in {404, 409, 422}
            raise
        delete_file = not used
        return JSONResponse(result, status_code=201, headers=context_headers(claims))
    except OSError:
        raise HTTPException(status_code=503, detail="Attachment storage is unavailable") from None
    finally:
        if delete_file:
            path.unlink(missing_ok=True)


@router.delete("/{attachment_id}", include_in_schema=False)
async def remove(work_package_id: int, procurement_request_id: int, attachment_id: int,
                 request: Request, credentials: InternalCredentials):
    claims = await verify_context(request, credentials, "remove_attachment", work_package_id=work_package_id,
                                  procurement_request_id=procurement_request_id)
    if not positive_id(attachment_id):
        raise HTTPException(status_code=404, detail="Attachment not found")
    result = await run_in_threadpool(drafts.database_call, request.app.state.database_url, remove_file,
                                     *drafts.scope(claims, work_package_id), procurement_request_id,
                                     version_claim(claims), attachment_id)
    return JSONResponse(result, headers=context_headers(claims))
