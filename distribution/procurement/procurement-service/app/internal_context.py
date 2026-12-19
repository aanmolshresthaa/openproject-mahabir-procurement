import hashlib
import os
import re
from typing import Annotated

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer


router = APIRouter(prefix="/internal/v1")
bearer = HTTPBearer(auto_error=False)
InternalCredentials = Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]


@router.get("/work-packages/{work_package_id}/context", status_code=204, include_in_schema=False)
async def work_package_context(
    work_package_id: int,
    request: Request,
    credentials: InternalCredentials,
) -> Response:
    claims = await verify_context(
        request, credentials, "read_work_package_context", work_package_id=work_package_id,
    )
    return Response(status_code=204, headers=context_headers(claims))


async def verify_context(request: Request, credentials: HTTPAuthorizationCredentials | None,
                         operation: str, *, work_package_id: int | None = None,
                         procurement_request_id: int | None = None, allow_query: bool = False,
                         service_subject: str | None = None, stream_body: bool = False) -> dict:
    if credentials is None:
        raise HTTPException(status_code=401, detail="Invalid internal context")

    key = os.environ.get("MAHABIR_PROCUREMENT_CONTEXT_KEY", "")
    source = os.environ.get("MAHABIR_OPENPROJECT_INSTANCE", "")
    if not re.fullmatch(r"[0-9a-f]{64}", key) or not source:
        raise HTTPException(status_code=503, detail="Internal context unavailable")

    try:
        claims = jwt.decode(
            credentials.credentials,
            key,
            algorithms=["HS256"],
            issuer="mahabir-openproject",
            audience="mahabir-procurement",
            options={
                "strict_aud": True,
                "require": ["iss", "aud", "sub", "iat", "exp", "jti", "source", "operation",
                            "method", "path", "body_sha256"],
            },
        )
    except (jwt.InvalidTokenError, ValueError, TypeError, OverflowError):
        raise HTTPException(status_code=401, detail="Invalid internal context") from None

    if not valid_context(claims, source, operation, request, service_subject) or (request.url.query and not allow_query):
        raise HTTPException(status_code=401, detail="Invalid internal context")
    if work_package_id is not None and not (
        positive_id(claims.get("project_id")) and matches_id(claims, "work_package_id", work_package_id)
    ):
        raise HTTPException(status_code=401, detail="Invalid internal context")
    if procurement_request_id is not None and not matches_id(claims, "procurement_request_id", procurement_request_id):
        raise HTTPException(status_code=401, detail="Invalid internal context")
    if stream_body:
        return claims
    body = await request.body()
    if len(body) > 262_144:
        raise HTTPException(status_code=413, detail="Request is too large")
    if (request.method == "GET" and body) or claims["body_sha256"] != hashlib.sha256(body).hexdigest():
        raise HTTPException(status_code=401, detail="Invalid internal context")

    return claims


def context_headers(claims: dict) -> dict[str, str]:
    return {"X-Request-ID": claims["jti"], "Cache-Control": "no-store"}


def positive_id(value: object) -> bool:
    return type(value) is int and 0 < value <= 2**63 - 1


def matches_id(claims: dict, name: str, expected: int) -> bool:
    value = claims.get(name)
    return positive_id(value) and value == expected


def valid_context(claims: dict, source: str, operation: str, request: Request, service_subject: str | None = None) -> bool:
    subject = claims["sub"]
    valid_subject = (subject == service_subject if service_subject else
                     bool(re.fullmatch(r"[1-9][0-9]{0,18}", subject)) and positive_id(int(subject)))
    return (
        claims["source"] == source
        and valid_subject
        and claims["operation"] == operation
        and claims["method"] == request.method
        and claims["path"] == request.url.path
        and claims.get("query", "") == request.url.query
        and type(claims["iat"]) is int
        and type(claims["exp"]) is int
        and 0 < claims["exp"] - claims["iat"] <= 30
        and bool(re.fullmatch(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}", claims["jti"]))
    )
