import logging
import os
from contextlib import asynccontextmanager

import psycopg
from fastapi import FastAPI
from fastapi.responses import JSONResponse

from app.drafts import router as draft_router
from app.attachments import router as attachment_router
from app.delivery import router as delivery_router
from app.delivery import worker_router as delivery_worker_router
from app.inbox import router as inbox_router
from app.internal_context import router as internal_context_router
from app.request_access import router as request_access_router
from app.review import router as review_router
from app.timeline import router as timeline_router
from app.submission import router as submission_router

logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI):
    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise RuntimeError("DATABASE_URL is required")
    app.state.database_url = database_url
    yield


app = FastAPI(title="Mahabir procurement foundation", version="0.0.1", lifespan=lifespan)
app.include_router(internal_context_router)
app.include_router(inbox_router)
app.include_router(request_access_router)
app.include_router(draft_router)
app.include_router(attachment_router)
app.include_router(delivery_router)
app.include_router(delivery_worker_router)
app.include_router(submission_router)
app.include_router(review_router)
app.include_router(timeline_router)


@app.get("/health")
def health():
    return {"status": "ok", "stage": "foundation"}


@app.get("/ready")
def ready():
    try:
        with psycopg.connect(app.state.database_url, connect_timeout=3) as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT 1")
                cursor.fetchone()
    except psycopg.Error:
        # Never include a DSN or database exception text in responses/logs.
        logger.warning("Procurement readiness failed: database unavailable")
        return JSONResponse(status_code=503, content={"status": "unavailable"})
    return {"status": "ready"}
