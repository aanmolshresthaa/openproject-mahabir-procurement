import base64
import hashlib
import json
import os
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import jwt
import psycopg
from fastapi.testclient import TestClient

from app.main import app
from app.request_access import load_request_access


KEY = "ab" * 32


class RequestAccessTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)
        self.addCleanup(self.db.close)
        self.assertEqual(
            self.db.execute("SELECT current_database(), current_user").fetchone(),
            ("procurement_dev", "procurement_app"),
        )
        self.draft = self.create_request(1, 41, 7, "draft")
        self.submitted = self.create_request(2, 42, 9, "in_review")
        self.db.execute("""
            INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
            VALUES (%s, 1, '{"schema_version": 1, "items": []}', 9)
        """, (self.submitted,))

        self.enterContext(patch.dict(os.environ, {
            "MAHABIR_PROCUREMENT_CONTEXT_KEY": KEY,
            "MAHABIR_OPENPROJECT_INSTANCE": "test-host",
        }))
        # Keep fixtures and the real access query in the same rollback-only transaction.
        self.enterContext(patch("app.request_access.lookup_access", side_effect=self.load_fixture_access))
        self.client = self.enterContext(TestClient(app))

    def test_request_location_returns_only_links_to_an_authenticated_gateway(self):
        path = f"/internal/v1/requests/{self.draft}/location"
        self.assertEqual(self.client.get(path).status_code, 401)
        outsider = self.token(path, "resolve_request_location", self.draft, actor=8)
        self.assertEqual(self.get(path, outsider).status_code, 404)

        owner = self.token(path, "resolve_request_location", self.draft, actor=7)
        response = self.get(path, owner)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"project_id": 1, "work_package_id": 41})

    def test_record_read_requires_signed_scope_and_draft_ownership(self):
        self.assertEqual(self.read_status(self.draft, 1, 41, actor=7), 204)
        self.assertEqual(self.read_status(self.draft, 1, 41, actor=8), 404)
        self.assertEqual(self.read_status(self.submitted, 2, 42, actor=8), 204)
        self.assertEqual(self.read_status(self.submitted, 1, 41, actor=7), 404)
        self.assertEqual(self.read_status(self.submitted, 1, 42, actor=8), 404)
        self.assertEqual(self.read_status(self.submitted, 2, 43, actor=8), 404)

    def test_tampered_actor_and_reused_signature_are_rejected(self):
        path = self.access_path(self.draft, 41)
        token = self.token(path, "read_request", self.draft, actor=8, project_id=1, work_package_id=41)
        header, _, signature = token.split(".")
        claims = jwt.decode(token, KEY, algorithms=["HS256"], audience="mahabir-procurement")
        claims["sub"] = "7"
        payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode().rstrip("=")
        self.assertEqual(self.get(path, f"{header}.{payload}.{signature}").status_code, 401)
        self.assertEqual(self.get(self.access_path(self.submitted, 41), token).status_code, 401)

        owner = self.token(path, "read_request", self.draft, actor=7, project_id=1, work_package_id=41)
        location_path = f"/internal/v1/requests/{self.draft}/location"
        self.assertEqual(self.get(location_path, owner).status_code, 401)
        self.assertEqual(self.client.post(path, headers={"Authorization": f"Bearer {owner}"}).status_code, 405)

    def test_edit_policy_requires_requester_and_editable_state(self):
        draft = load_request_access(self.db, self.draft)
        self.assertTrue(draft.editable_by(7))
        self.assertFalse(draft.editable_by(8))
        submitted = load_request_access(self.db, self.submitted)
        self.assertFalse(submitted.editable_by(9))
        self.db.execute("UPDATE procurement_requests SET status = 'changes_requested' WHERE id = %s", (self.submitted,))
        returned = load_request_access(self.db, self.submitted)
        self.assertTrue(returned.editable_by(9))
        self.assertTrue(returned.readable_by(8))

    def create_request(self, project, work_package, actor, status):
        return self.db.execute("""
            INSERT INTO procurement_requests
                (openproject_project_id, openproject_work_package_id, requester_user_id, status)
            VALUES (%s, %s, %s, %s) RETURNING id
        """, (project, work_package, actor, status)).fetchone()[0]

    def load_fixture_access(self, _database_url, request_id):
        return load_request_access(self.db, request_id)

    def read_status(self, request_id, project_id, work_package_id, actor):
        path = self.access_path(request_id, work_package_id)
        return self.get(path, self.token(path, "read_request", request_id, actor,
                                         project_id=project_id, work_package_id=work_package_id)).status_code

    def get(self, path, token):
        return self.client.get(path, headers={"Authorization": f"Bearer {token}"})

    @staticmethod
    def access_path(request_id, work_package_id):
        return f"/internal/v1/work-packages/{work_package_id}/requests/{request_id}/access"

    @staticmethod
    def token(path, operation, request_id, actor, **scope):
        now = int(time.time())
        return jwt.encode({
            "iss": "mahabir-openproject", "aud": "mahabir-procurement", "source": "test-host",
            "sub": str(actor), "iat": now, "exp": now + 30, "jti": str(uuid4()),
            "procurement_request_id": request_id, "operation": operation, "method": "GET", "path": path,
            "body_sha256": hashlib.sha256(b"").hexdigest(), **scope,
        }, KEY, algorithm="HS256")
