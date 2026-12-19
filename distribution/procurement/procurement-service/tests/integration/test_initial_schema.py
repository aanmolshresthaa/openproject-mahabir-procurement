"""Exercise the migrated schema against local PostgreSQL; roll back all fixture rows."""

import os
import unittest
from decimal import Decimal
from uuid import uuid4

import psycopg
from psycopg import errors


class InitialSchemaTests(unittest.TestCase):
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

    def test_one_request_can_have_many_people_items_comments_and_files(self):
        for user_id, stage in [(11, "reviewer"), (12, "reviewer"), (20, "final_approver"), (21, "final_approver")]:
            self.db.execute("""
                INSERT INTO request_assignments (request_id, openproject_user_id, stage)
                VALUES (%s, %s, %s)
            """, (self.request_id, user_id, stage))
        self.insert_item(1, "Cement", Decimal("10"), "bag")
        self.insert_item(2, "Pipe", Decimal("2.375"), "metre")
        self.db.execute("""
            INSERT INTO procurement_events (request_id, actor_user_id, event_type, message)
            VALUES (%s, 7, 'comment_added', 'Check the drawing')
        """, (self.request_id,))
        self.db.execute("""
            INSERT INTO request_attachments
                (request_id, original_filename, storage_key, media_type, size_bytes, sha256, uploaded_by_user_id)
            VALUES (%s, 'drawing.pdf', %s, 'application/pdf', 100, %s, 7)
        """, (self.request_id, uuid4().hex, "a" * 64))

        summary = self.db.execute("""
            SELECT r.status, r.lock_version,
                (SELECT count(*) FROM request_assignments a WHERE a.request_id = r.id AND a.stage = 'reviewer'),
                (SELECT count(*) FROM request_assignments a WHERE a.request_id = r.id AND a.stage = 'final_approver'),
                (SELECT array_agg(i.quantity ORDER BY i.position) FROM request_items i WHERE i.request_id = r.id),
                (SELECT e.message FROM procurement_events e WHERE e.request_id = r.id AND e.event_type = 'comment_added'),
                (SELECT f.validation_status FROM request_attachments f WHERE f.request_id = r.id)
            FROM procurement_requests r WHERE r.id = %s
        """, (self.request_id,)).fetchall()
        self.assertEqual(summary, [("draft", 1, 2, 2, [Decimal("10.000"), Decimal("2.375")], "Check the drawing", "pending")])

    def test_constraints_reject_invalid_rows_and_changes_to_timeline(self):
        with self.assertRaises(errors.ForeignKeyViolation), self.db.transaction():
            self.db.execute("""
                INSERT INTO request_items (request_id, position, description, quantity, unit)
                VALUES (-1, 1, 'Orphan', 1, 'each')
            """)
        for quantity in [Decimal("-1"), Decimal("0"), Decimal("NaN")]:
            with self.subTest(quantity=quantity):
                with self.assertRaises(errors.CheckViolation), self.db.transaction():
                    self.insert_item(1, "Invalid", quantity, "bag")
        with self.assertRaises(errors.CheckViolation), self.db.transaction():
            self.insert_item(1, "Invalid rate", Decimal("1"), "bag", Decimal("-1"))

        assignment = """
            INSERT INTO request_assignments (request_id, openproject_user_id, stage)
            VALUES (%s, 11, 'reviewer')
        """
        self.db.execute(assignment, (self.request_id,))
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.db.execute(assignment, (self.request_id,))

        with self.assertRaises(errors.CheckViolation), self.db.transaction():
            self.db.execute("""
                INSERT INTO procurement_events (request_id, event_type, message)
                VALUES (%s, 'comment_added', 'Missing actor')
            """, (self.request_id,))
        self.db.execute("""
            INSERT INTO procurement_events (request_id, actor_user_id, event_type, message)
            VALUES (%s, 7, 'comment_added', 'Original')
        """, (self.request_id,))
        with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("UPDATE procurement_events SET message = 'Edited' WHERE request_id = %s", (self.request_id,))
        with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
            self.db.execute("DELETE FROM procurement_events WHERE request_id = %s", (self.request_id,))

    def insert_item(self, position, description, quantity, unit, rate=None):
        self.db.execute("""
            INSERT INTO request_items (request_id, position, description, quantity, unit, estimated_unit_rate)
            VALUES (%s, %s, %s, %s, %s, %s)
        """, (self.request_id, position, description, quantity, unit, rate))
