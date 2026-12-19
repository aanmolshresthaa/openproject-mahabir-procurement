import hashlib
import os
import time
import unittest
from unittest.mock import patch
from uuid import uuid4

import jwt
from fastapi.testclient import TestClient

from app.main import app


KEY = "ab" * 32
PATH = "/internal/v1/work-packages/42/context"


class InternalContextTests(unittest.TestCase):
    def setUp(self):
        settings = patch.dict(os.environ, {
            "MAHABIR_PROCUREMENT_CONTEXT_KEY": KEY,
            "MAHABIR_OPENPROJECT_INSTANCE": "test-host",
        })
        settings.start()
        self.addCleanup(settings.stop)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        now = int(time.time())
        self.claims = {
            "iss": "mahabir-openproject", "aud": "mahabir-procurement", "source": "test-host",
            "sub": "7", "project_id": 3, "work_package_id": 42,
            "operation": "read_work_package_context", "method": "GET", "path": PATH,
            "body_sha256": hashlib.sha256(b"").hexdigest(), "iat": now, "exp": now + 30,
            "jti": str(uuid4()),
        }

    def test_signed_context_returns_only_request_acknowledgement(self):
        response = self.client.get(PATH, headers=self.authorization())
        self.assertEqual(response.status_code, 204)
        self.assertEqual(response.headers["X-Request-ID"], self.claims["jti"])
        self.assertEqual(response.content, b"")

    def test_rejects_invalid_authentication_and_request_binding(self):
        expired = self.claims["iat"] - 1
        cases = [
            ({}, PATH),
            (self.authorization(key="cd" * 32), PATH),
            (self.authorization(iat=expired - 30, exp=expired), PATH),
            (self.authorization(iss="another-issuer"), PATH),
            (self.authorization(aud="another-service"), PATH),
            (self.authorization(source="another-host"), PATH),
            (self.authorization(sub="0"), PATH),
            (self.authorization(operation="approve"), PATH),
            (self.authorization(method="POST"), PATH),
            (self.authorization(body_sha256="0" * 64), PATH),
            (self.authorization(), PATH.replace("42", "43")),
            (self.authorization(), PATH + "?project_id=8"),
        ]
        for index, (headers, path) in enumerate(cases):
            with self.subTest(case=index):
                response = self.client.get(path, headers=headers)
                self.assertEqual(response.status_code, 401)
                self.assertEqual(response.json(), {"detail": "Invalid internal context"})
        response = self.client.request("GET", PATH, headers=self.authorization(), content=b"unsigned")
        self.assertEqual(response.status_code, 401)

    def test_missing_service_configuration_fails_closed(self):
        with patch.dict(os.environ, {"MAHABIR_PROCUREMENT_CONTEXT_KEY": ""}):
            self.assertEqual(self.client.get(PATH, headers=self.authorization()).status_code, 503)

    def authorization(self, key=KEY, **overrides):
        token = jwt.encode(self.claims | overrides, key, algorithm="HS256")
        return {"Authorization": f"Bearer {token}"}
