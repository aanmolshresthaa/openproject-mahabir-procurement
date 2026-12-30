import hashlib
import os
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import jwt
import psycopg
from fastapi.testclient import TestClient
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from app.main import app


KEY = "ab" * 32
PATH = "/internal/v1/inbox"
# Reserve a fresh block of actor IDs so committed dev data cannot enter these actor-wide queries.
REQUESTER = (uuid4().int & ((1 << 60) - 1)) + (1 << 60)
REVIEWER = REQUESTER + 1
APPROVER = REQUESTER + 2
OUTSIDER = REQUESTER + 3
OTHER_ASSIGNEE = REQUESTER + 4


class InboxTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row)
        self.addCleanup(self.db.close)
        self.assertEqual(
            self.db.execute("SELECT current_database(), current_user").fetchone(),
            {"current_database": "procurement_dev", "current_user": "procurement_app"},
        )
        self.enterContext(patch.dict(os.environ, {
            "MAHABIR_PROCUREMENT_CONTEXT_KEY": KEY,
            "MAHABIR_OPENPROJECT_INSTANCE": "test-host",
        }))
        # Run the route's real query inside the fixture transaction, rolled back on close.
        self.enterContext(patch("app.inbox.drafts.database_call", side_effect=self.load_fixtures))
        self.client = self.enterContext(TestClient(app))

    def test_roles_and_decisions_follow_workflow_state(self):
        draft = self.create_request("draft")
        in_review = self.create_submitted("in_review")
        self.create_submitted("in_review", reviewer_outcome="approved")
        self.create_submitted("reviewed", reviewer_outcome="approved", approver_outcome="approved")
        reviewed = self.create_submitted("reviewed", reviewer_outcome="approved")
        returned = self.create_submitted("changes_requested", reviewer_outcome="changes_requested")
        approved = self.create_submitted("approved", reviewer_outcome="approved", approver_outcome="approved")
        self.create_submitted("sent_to_procurement", reviewer_outcome="approved", approver_outcome="approved")
        self.create_submitted("rejected", reviewer_outcome="rejected")

        # Saving the assignment in an unsubmitted draft gives the proposed assignee no inbox entry.
        self.db.execute("""
            INSERT INTO request_assignments (request_id, openproject_user_id, stage) VALUES (%s, %s, 'reviewer')
        """, (draft, REVIEWER))

        requester = self.entries(REQUESTER)
        reviewer = self.entries(REVIEWER)
        approver = self.entries(APPROVER)
        self.assertEqual(self.actions(requester), {draft: "submit", returned: "revise"})
        self.assertEqual(self.actions(reviewer), {in_review: "review"})
        self.assertEqual(self.actions(approver), {reviewed: "approve", approved: "handoff"})
        self.assertEqual(len(requester), 7)
        self.assertEqual(len(reviewer), 6)
        self.assertEqual(len(approver), 6)
        self.assertEqual(self.entries(OUTSIDER), [])
        returned_row = next(row for row in reviewer if row["id"] == returned)
        self.assertTrue(returned_row["updated_at"])
        self.assertEqual({k: v for k, v in returned_row.items() if k != "updated_at"}, {
            "id": returned, "project_id": 1, "work_package_id": 41, "title": "Revision 1",
            "description": "Revision 1", "revision": 1, "requester_user_id": REQUESTER, "item_count": 0,
            "estimated_total": None, "pending_ids": [],
            "status": "changes_requested", "relation": "assignee", "bucket": "waiting", "action": None,
        })
        self.assertTrue(all(row["relation"] == "requester" for row in requester))

    def test_only_latest_submitted_assignments_and_title_are_used(self):
        request_id = self.create_submitted("in_review", reviewer_outcome="changes_requested")
        self.add_revision(request_id, 2, [(OUTSIDER, "reviewer", None), (OUTSIDER, "final_approver", None)])
        self.db.execute("""
            INSERT INTO request_assignments (request_id, openproject_user_id, stage) VALUES (%s, %s, 'reviewer')
        """, (request_id, REVIEWER))

        self.assertEqual(self.entries(REVIEWER), [])
        self.assertEqual(self.entries(APPROVER), [])
        visible = self.entries(OUTSIDER)
        self.assertEqual([{k: v for k, v in row.items() if k != "updated_at"} for row in visible], [{
            "id": request_id, "project_id": 1, "work_package_id": 41, "title": "Revision 2",
            "description": "Revision 2", "revision": 2, "requester_user_id": REQUESTER, "item_count": 0,
            "estimated_total": None, "pending_ids": [OUTSIDER],
            "status": "in_review", "relation": "assignee", "bucket": "action", "action": "review",
        }])

    def test_project_register_hides_other_drafts_and_uses_submitted_snapshot(self):
        from app.inbox import list_project_requests

        mine = self.create_request("draft", project_id=REQUESTER)
        self.create_request("draft", actor=OUTSIDER, project_id=REQUESTER)
        submitted = self.create_submitted("changes_requested", reviewer_outcome="changes_requested",
                                          project_id=REQUESTER)
        self.create_submitted("in_review", project_id=OUTSIDER)
        page = list_project_requests(self.db, REQUESTER, REQUESTER, None)
        self.assertEqual([row["id"] for row in page["requests"]], [submitted, mine])
        self.assertEqual(page["requests"][0]["description"], "Revision 1")
        self.assertEqual(page["requests"][1]["description"], "Mutable title")

    def test_cursor_is_signed_and_paginates_without_duplicates(self):
        first = self.create_request("draft")
        self.create_request("draft", actor=OUTSIDER)
        second = self.create_request("draft")
        third = self.create_request("draft")
        self.enterContext(patch("app.inbox.PAGE_SIZE", 2))

        self.assertEqual(self.client.get(PATH).status_code, 401)
        initial = self.get(REQUESTER)
        self.assertEqual(initial.headers["Cache-Control"], "no-store")
        self.assertEqual([row["id"] for row in initial.json()["requests"]], [third, second])
        self.assertEqual(initial.json()["next_before_id"], second)
        cursor = f"before_id={second}"
        next_page = self.get(REQUESTER, cursor).json()
        self.assertEqual([row["id"] for row in next_page["requests"]], [first])
        self.assertIsNone(next_page["next_before_id"])

        for invalid in ("before_id=0", "before_id=9223372036854775808", "actor_id=74",
                        f"{cursor}&{cursor}"):
            with self.subTest(query=invalid):
                self.assertEqual(self.get(REQUESTER, invalid).status_code, 422)
        mismatched = self.client.get(f"{PATH}?before_id={third}", headers=self.headers(REQUESTER, cursor))
        self.assertEqual(mismatched.status_code, 401)

    def create_request(self, status, actor=REQUESTER, project_id=1):
        return self.db.execute("""
            INSERT INTO procurement_requests
                (openproject_project_id, openproject_work_package_id, requester_user_id, title, status)
            VALUES (%s, 41, %s, 'Mutable title', %s) RETURNING id
        """, (project_id, actor, status)).fetchone()["id"]

    def create_submitted(self, status, reviewer_outcome=None, approver_outcome=None, project_id=1):
        request_id = self.create_request(status, project_id=project_id)
        assignments = [
            (REVIEWER, "reviewer", reviewer_outcome), (APPROVER, "final_approver", approver_outcome),
        ]
        if status == "in_review" and reviewer_outcome == "approved":
            assignments.append((OTHER_ASSIGNEE, "reviewer", None))
        if status == "reviewed" and approver_outcome == "approved":
            assignments.append((OTHER_ASSIGNEE, "final_approver", None))
        self.add_revision(request_id, 1, assignments)
        return request_id

    def add_revision(self, request_id, number, assignments):
        snapshot = Jsonb({"schema_version": 1, "items": [], "title": f"Revision {number}"})
        revision_id = self.db.execute("""
            INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
            VALUES (%s, %s, %s, %s) RETURNING id
        """, (request_id, number, snapshot, REQUESTER)).fetchone()["id"]
        for actor, stage, outcome in assignments:
            assignment_id = self.db.execute("""
                INSERT INTO revision_assignments (revision_id, openproject_user_id, stage)
                VALUES (%s, %s, %s) RETURNING id
            """, (revision_id, actor, stage)).fetchone()["id"]
            if outcome:
                self.db.execute("""
                    INSERT INTO request_decisions (revision_assignment_id, outcome) VALUES (%s, %s)
                """, (assignment_id, outcome))

    def load_fixtures(self, _database_url, query, *args):
        return query(self.db, *args)

    def entries(self, actor):
        response = self.get(actor)
        self.assertEqual(response.status_code, 200)
        return response.json()["requests"]

    def get(self, actor, query=""):
        path = f"{PATH}?{query}" if query else PATH
        return self.client.get(path, headers=self.headers(actor, query))

    @staticmethod
    def actions(rows):
        return {row["id"]: row["action"] for row in rows if row["bucket"] == "action"}

    @staticmethod
    def headers(actor, query):
        now = int(time.time())
        token = jwt.encode({
            "iss": "mahabir-openproject", "aud": "mahabir-procurement", "source": "test-host",
            "sub": str(actor), "iat": now, "exp": now + 30, "jti": str(uuid4()),
            "operation": "list_inbox_candidates", "method": "GET", "path": PATH, "query": query,
            "body_sha256": hashlib.sha256(b"").hexdigest(),
        }, KEY, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}
