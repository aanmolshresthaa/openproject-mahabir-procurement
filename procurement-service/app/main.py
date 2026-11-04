import json
import os
from contextlib import contextmanager
from decimal import Decimal
from pathlib import Path

import psycopg
from psycopg.rows import dict_row
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, Response
from pydantic import BaseModel, Field


DATABASE_URL = os.environ["DATABASE_URL"]
OPENPROJECT_ORIGIN = os.getenv("OPENPROJECT_ORIGIN", "http://localhost:8080")
EMAIL_TO = os.getenv("PROCUREMENT_EMAIL_TO", "procurement@example.com")

app = FastAPI(title="Mahabir Procurement", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[OPENPROJECT_ORIGIN],
    allow_methods=["*"],
    allow_headers=["*"],
)


@contextmanager
def db():
    with psycopg.connect(DATABASE_URL, row_factory=dict_row) as connection:
        with connection.cursor() as cursor:
            yield cursor
        connection.commit()


class Actor(BaseModel):
    id: int
    name: str


class Person(Actor):
    pass


class LineItem(BaseModel):
    description: str = Field(min_length=1, max_length=500)
    quantity: Decimal = Field(gt=0)
    unit: str = Field(min_length=1, max_length=50)
    estimated_rate: Decimal = Field(ge=0)


class RequestCreate(BaseModel):
    openproject_work_package_id: int
    work_package_subject: str
    openproject_project_id: int | None = None
    requester: Person
    reviewer: Person
    approver: Person
    items: list[LineItem] = Field(min_length=1)


class Action(BaseModel):
    actor: Actor
    comment: str = ""


class ItemsUpdate(BaseModel):
    actor: Actor
    items: list[LineItem] = Field(min_length=1)
    comment: str = ""


TRANSITIONS = {
    "submit": ({"draft", "changes_requested"}, "in_review", "Submitted for review"),
    "request_changes": ({"in_review", "reviewed"}, "changes_requested", "Returned for revision"),
    "review": ({"in_review"}, "reviewed", "Reviewer approved"),
    "approve": ({"reviewed"}, "approved", "Final approver approved"),
    "reject": ({"in_review", "reviewed"}, "rejected", "Request rejected"),
    "send": ({"approved"}, "sent_to_procurement", f"Sent to {EMAIL_TO}"),
}


def request_snapshot(cursor, request_id: int):
    cursor.execute("SELECT * FROM procurement_requests WHERE id = %s", (request_id,))
    request = cursor.fetchone()
    if not request:
        raise HTTPException(404, "Procurement request not found")
    cursor.execute(
        "SELECT *, quantity * estimated_rate AS total FROM procurement_items "
        "WHERE request_id = %s ORDER BY position, id",
        (request_id,),
    )
    request["items"] = cursor.fetchall()
    request["total"] = sum((item["total"] for item in request["items"]), Decimal("0"))
    cursor.execute(
        "SELECT * FROM procurement_events WHERE request_id = %s ORDER BY id DESC",
        (request_id,),
    )
    request["events"] = cursor.fetchall()
    return request


def require_actor(request, actor: Actor, role: str):
    expected_id = request[f"{role}_id"]
    if actor.id != expected_id:
        raise HTTPException(403, f"Only the assigned {role} may perform this action")


@app.get("/health")
def health():
    with db() as cursor:
        cursor.execute("SELECT 1 AS ok")
        return cursor.fetchone()


@app.get("/api/requests")
def requests(work_package_id: int):
    with db() as cursor:
        cursor.execute(
            "SELECT id FROM procurement_requests WHERE openproject_work_package_id = %s "
            "ORDER BY id DESC",
            (work_package_id,),
        )
        ids = [row["id"] for row in cursor.fetchall()]
        return [request_snapshot(cursor, request_id) for request_id in ids]


@app.get("/api/project-requests")
def project_requests(project_id: int):
    with db() as cursor:
        cursor.execute(
            "SELECT id FROM procurement_requests WHERE openproject_project_id = %s "
            "ORDER BY updated_at DESC, id DESC",
            (project_id,),
        )
        ids = [row["id"] for row in cursor.fetchall()]
        return [request_snapshot(cursor, request_id) for request_id in ids]


def action_item_filter(actor_id: int, work_package_id: int | None, project_ids: str | None):
    where = [
        """(
          (requester_id = %s AND status IN ('draft', 'changes_requested'))
          OR (reviewer_id = %s AND status = 'in_review')
          OR (approver_id = %s AND status IN ('reviewed', 'approved'))
        )"""
    ]
    values: list[object] = [actor_id, actor_id, actor_id]
    if work_package_id is not None:
        where.append("openproject_work_package_id = %s")
        values.append(work_package_id)
    if project_ids is not None:
        allowed_projects = [int(value) for value in project_ids.split(",") if value.strip()]
        where.append("openproject_project_id = ANY(%s)")
        values.append(allowed_projects or [-1])
    return " AND ".join(where), values


def involved_item_filter(actor_id: int, project_ids: str | None):
    where = [
        "(requester_id = %s OR reviewer_id = %s OR approver_id = %s)",
        "status NOT IN ('sent_to_procurement', 'rejected')",
    ]
    values: list[object] = [actor_id, actor_id, actor_id]
    if project_ids is not None:
        allowed_projects = [int(value) for value in project_ids.split(",") if value.strip()]
        where.append("openproject_project_id = ANY(%s)")
        values.append(allowed_projects or [-1])
    return " AND ".join(where), values


@app.get("/api/action-items/count")
def action_item_count(
    actor_id: int,
    work_package_id: int | None = None,
    project_ids: str | None = None,
):
    where, values = action_item_filter(actor_id, work_package_id, project_ids)
    with db() as cursor:
        cursor.execute(f"SELECT count(*) AS count FROM procurement_requests WHERE {where}", values)
        return cursor.fetchone()


@app.get("/api/action-items")
def action_items(
    actor_id: int,
    project_ids: str | None = None,
    include_waiting: bool = False,
):
    if include_waiting:
        where, values = involved_item_filter(actor_id, project_ids)
    else:
        where, values = action_item_filter(actor_id, None, project_ids)
    with db() as cursor:
        cursor.execute(
            f"SELECT id FROM procurement_requests WHERE {where} ORDER BY updated_at DESC, id DESC",
            values,
        )
        return [request_snapshot(cursor, row["id"]) for row in cursor.fetchall()]


@app.post("/api/requests", status_code=201)
def create_request(payload: RequestCreate):
    with db() as cursor:
        cursor.execute(
            """INSERT INTO procurement_requests (
              openproject_work_package_id, work_package_subject, openproject_project_id,
              requester_id, requester_name, reviewer_id, reviewer_name,
              approver_id, approver_name
            ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s) RETURNING id""",
            (
                payload.openproject_work_package_id,
                payload.work_package_subject,
                payload.openproject_project_id,
                payload.requester.id,
                payload.requester.name,
                payload.reviewer.id,
                payload.reviewer.name,
                payload.approver.id,
                payload.approver.name,
            ),
        )
        request_id = cursor.fetchone()["id"]
        for position, item in enumerate(payload.items, 1):
            cursor.execute(
                "INSERT INTO procurement_items "
                "(request_id, description, quantity, unit, estimated_rate, position) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (request_id, item.description, item.quantity, item.unit, item.estimated_rate, position),
            )
        snapshot = {"items": [item.model_dump(mode="json") for item in payload.items]}
        cursor.execute(
            "INSERT INTO procurement_events "
            "(request_id,event_type,actor_id,actor_name,message,snapshot) "
            "VALUES (%s,'created',%s,%s,'Procurement request created',%s)",
            (request_id, payload.requester.id, payload.requester.name, json.dumps(snapshot)),
        )
        return request_snapshot(cursor, request_id)


@app.post("/api/requests/{request_id}/actions/{action}")
def transition(request_id: int, action: str, payload: Action):
    if action not in TRANSITIONS:
        raise HTTPException(400, "Unknown workflow action")
    allowed, next_status, label = TRANSITIONS[action]
    with db() as cursor:
        current = request_snapshot(cursor, request_id)
        if current["status"] not in allowed:
            raise HTTPException(409, f"Cannot {action} a {current['status']} request")
        if action == "submit":
            require_actor(current, payload.actor, "requester")
        elif action == "review":
            require_actor(current, payload.actor, "reviewer")
        elif action in {"approve", "send"}:
            require_actor(current, payload.actor, "approver")
        elif action in {"request_changes", "reject"}:
            role = "reviewer" if current["status"] == "in_review" else "approver"
            require_actor(current, payload.actor, role)
        revision = current["revision"] + (1 if action == "submit" and current["status"] == "changes_requested" else 0)
        cursor.execute(
            "UPDATE procurement_requests SET status=%s, revision=%s, updated_at=now() WHERE id=%s",
            (next_status, revision, request_id),
        )
        message = label + (f": {payload.comment}" if payload.comment.strip() else "")
        cursor.execute(
            "INSERT INTO procurement_events "
            "(request_id,event_type,actor_id,actor_name,message,snapshot) VALUES (%s,%s,%s,%s,%s,%s)",
            (request_id, action, payload.actor.id, payload.actor.name, message, json.dumps({"from": current["status"], "to": next_status, "revision": revision})),
        )
        return request_snapshot(cursor, request_id)


@app.put("/api/requests/{request_id}/items")
def update_items(request_id: int, payload: ItemsUpdate):
    with db() as cursor:
        current = request_snapshot(cursor, request_id)
        require_actor(current, payload.actor, "requester")
        if current["status"] not in {"draft", "changes_requested"}:
            raise HTTPException(409, "Items can only be edited in draft or while revising")
        before = [
            {key: str(item[key]) for key in ("description", "quantity", "unit", "estimated_rate")}
            for item in current["items"]
        ]
        cursor.execute("DELETE FROM procurement_items WHERE request_id = %s", (request_id,))
        for position, item in enumerate(payload.items, 1):
            cursor.execute(
                "INSERT INTO procurement_items "
                "(request_id, description, quantity, unit, estimated_rate, position) "
                "VALUES (%s,%s,%s,%s,%s,%s)",
                (request_id, item.description, item.quantity, item.unit, item.estimated_rate, position),
            )
        after = [item.model_dump(mode="json") for item in payload.items]
        message = "Line items revised" + (f": {payload.comment}" if payload.comment.strip() else "")
        cursor.execute(
            "UPDATE procurement_requests SET updated_at=now() WHERE id=%s",
            (request_id,),
        )
        cursor.execute(
            "INSERT INTO procurement_events "
            "(request_id,event_type,actor_id,actor_name,message,snapshot) "
            "VALUES (%s,'items_revised',%s,%s,%s,%s)",
            (request_id, payload.actor.id, payload.actor.name, message, json.dumps({"before": before, "after": after})),
        )
        return request_snapshot(cursor, request_id)


@app.post("/api/requests/{request_id}/comments")
def comment(request_id: int, payload: Action):
    if not payload.comment.strip():
        raise HTTPException(422, "Comment is required")
    with db() as cursor:
        request_snapshot(cursor, request_id)
        cursor.execute(
            "INSERT INTO procurement_events "
            "(request_id,event_type,actor_id,actor_name,message,snapshot) VALUES (%s,'comment',%s,%s,%s,'{}')",
            (request_id, payload.actor.id, payload.actor.name, payload.comment.strip()),
        )
        return request_snapshot(cursor, request_id)


@app.get("/", response_class=HTMLResponse)
def index():
    return HTMLResponse(
        (Path(__file__).with_name("index.html")).read_text(),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/ui-javascript")
def ui_javascript():
    return Response(
        (Path(__file__).with_name("ui.js")).read_text(),
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/inbox", response_class=HTMLResponse)
def inbox():
    return HTMLResponse(
        (Path(__file__).with_name("inbox.html")).read_text(),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/project", response_class=HTMLResponse)
def project():
    return HTMLResponse(
        (Path(__file__).with_name("project.html")).read_text(),
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/inbox-javascript")
def inbox_javascript():
    return Response(
        (Path(__file__).with_name("inbox.js")).read_text(),
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/project-javascript")
def project_javascript():
    return Response(
        (Path(__file__).with_name("project.js")).read_text(),
        media_type="application/javascript",
        headers={"Cache-Control": "no-store"},
    )
