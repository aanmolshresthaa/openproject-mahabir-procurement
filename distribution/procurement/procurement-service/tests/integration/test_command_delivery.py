"""Verify command and email records using the restricted backend login."""

import os
import unittest
from uuid import uuid4

import psycopg
from psycopg import errors
from psycopg.types.json import Jsonb


class CommandDeliveryTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)
        self.addCleanup(self.db.close)
        self.assertEqual(
            self.db.execute("SELECT current_database(), current_user").fetchone(),
            ("procurement_dev", "procurement_app"),
        )
        self.request_id = self.db.execute("""
            INSERT INTO procurement_requests
                (openproject_work_package_id, openproject_project_id, requester_user_id)
            VALUES (42, 1, 7) RETURNING id
        """).fetchone()[0]

    def test_command_receipt_is_unique_per_actor_command_and_key(self):
        key = uuid4().hex
        result = {"request_id": self.request_id, "status": "approved"}
        insert = """
            INSERT INTO command_receipts (
                actor_user_id, command, retry_key, request_id,
                payload_sha256, response_status, response_body
            ) VALUES (%s, %s, %s, %s, %s, 200, %s)
        """
        self.db.execute(insert, (7, "approve", key, self.request_id, "a" * 64, Jsonb(result)))
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.db.execute(insert, (7, "approve", key, self.request_id, "b" * 64, Jsonb(result)))
        self.db.execute(insert, (8, "approve", key, self.request_id, "a" * 64, Jsonb(result)))
        self.db.execute(insert, (7, "reject", key, self.request_id, "a" * 64, Jsonb(result)))

        receipt = self.db.execute("""
            SELECT payload_sha256, response_status, response_body
            FROM command_receipts WHERE actor_user_id = 7 AND command = 'approve' AND retry_key = %s
        """, (key,)).fetchone()
        self.assertEqual(receipt, ("a" * 64, 200, result))
        with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("UPDATE command_receipts SET response_status = 201 WHERE retry_key = %s", (key,))

    def test_delivery_intent_and_attempt_constraints(self):
        event_id = self.db.execute("""
            INSERT INTO procurement_events (request_id, actor_user_id, event_type)
            VALUES (%s, 7, 'handoff_requested') RETURNING id
        """, (self.request_id,)).fetchone()[0]
        insert = """
            INSERT INTO email_delivery_intents (event_id, purpose, recipient_address)
            VALUES (%s, 'procurement_handoff', 'procurement@example.test') RETURNING id
        """
        intent = self.db.execute(insert, (event_id,)).fetchone()[0]
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.db.execute(insert, (event_id,))
        with self.assertRaises(errors.ForeignKeyViolation), self.db.transaction():
            self.start_attempt(-1)

        first = self.start_attempt(intent)
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.start_attempt(intent)
        with self.assertRaises(errors.CheckViolation), self.db.transaction():
            self.db.execute("UPDATE email_delivery_attempts SET outcome = 'accepted' WHERE id = %s", (first,))

        self.finish_attempt(first, "unknown")
        with self.assertRaises(errors.ObjectNotInPrerequisiteState), self.db.transaction():
            self.finish_attempt(first, "failed")
        second = self.start_attempt(intent)
        self.finish_attempt(second, "failed")
        third = self.start_attempt(intent)
        self.finish_attempt(third, "accepted")
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.start_attempt(intent)
        with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("DELETE FROM email_delivery_attempts WHERE id = %s", (first,))

        outcomes = self.db.execute("""
            SELECT outcome FROM email_delivery_attempts WHERE intent_id = %s ORDER BY id
        """, (intent,)).fetchall()
        self.assertEqual(outcomes, [("unknown",), ("failed",), ("accepted",)])

    def start_attempt(self, intent_id):
        return self.db.execute("""
            INSERT INTO email_delivery_attempts (intent_id) VALUES (%s) RETURNING id
        """, (intent_id,)).fetchone()[0]

    def finish_attempt(self, attempt_id, outcome):
        self.db.execute("""
            UPDATE email_delivery_attempts
            SET outcome = %s, completed_at = clock_timestamp()
            WHERE id = %s
        """, (outcome, attempt_id))
