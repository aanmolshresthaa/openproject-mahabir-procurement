import os
import unittest
from unittest.mock import patch

import psycopg
from fastapi.testclient import TestClient

from app.main import app


class HealthTests(unittest.TestCase):
    def test_missing_database_configuration_prevents_startup(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaisesRegex(RuntimeError, "DATABASE_URL is required"):
                with TestClient(app):
                    pass

    def test_liveness_survives_database_outage_and_readiness_hides_secrets(self):
        secret_dsn = "postgresql://user:secret-password@database/procurement"
        with patch.dict(os.environ, {"DATABASE_URL": secret_dsn}):
            with TestClient(app) as client:
                with patch("app.main.psycopg.connect", side_effect=psycopg.OperationalError(secret_dsn)):
                    self.assertEqual(client.get("/health").status_code, 200)
                    response = client.get("/ready")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.json(), {"status": "unavailable"})
        self.assertNotIn("secret-password", response.text)

if __name__ == "__main__":
    unittest.main()
