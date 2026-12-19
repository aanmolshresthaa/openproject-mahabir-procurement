"""Verify revision history constraints in the isolated procurement database."""

import os
import unittest

import psycopg
from psycopg import errors, sql
from psycopg.types.json import Jsonb


class RequestHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5)
        self.addCleanup(self.db.close)
        self.assertEqual(
            self.db.execute("SELECT current_database(), current_user").fetchone(),
            ("procurement_dev", "procurement_app"),
        )
        self.request_id = self.create_request(project_id=1)

    def test_resubmission_keeps_its_own_snapshot_assignments_and_decisions(self):
        first = self.create_revision(1, self.snapshot("10.000"))
        self.decide(self.assign(first, 11, "reviewer"), "changes_requested")

        self.db.execute("UPDATE procurement_requests SET title = 'Revised cement order' WHERE id = %s", (self.request_id,))
        second = self.create_revision(2, self.snapshot("8.000", title="Revised cement order"))
        self.decide(self.assign(second, 11, "reviewer"), "approved")
        self.decide(self.assign(second, 11, "final_approver"), "approved")

        rows = self.db.execute("""
            SELECT r.revision_number, r.snapshot ->> 'title',
                   r.snapshot -> 'items' -> 0 ->> 'quantity',
                   a.openproject_user_id, a.stage, d.outcome
            FROM request_revisions r
            JOIN revision_assignments a ON a.revision_id = r.id
            JOIN request_decisions d ON d.revision_assignment_id = a.id
            WHERE r.request_id = %s
            ORDER BY r.revision_number, a.stage
        """, (self.request_id,)).fetchall()
        self.assertEqual(rows, [
            (1, "Cement order", "10.000", 11, "reviewer", "changes_requested"),
            (2, "Revised cement order", "8.000", 11, "final_approver", "approved"),
            (2, "Revised cement order", "8.000", 11, "reviewer", "approved"),
        ])

    def test_constraints_reject_duplicates_invalid_snapshots_and_cross_project_events(self):
        snapshot = self.snapshot("10.000")
        revision = self.create_revision(1, snapshot)
        assignment = self.assign(revision, 11, "reviewer")
        self.decide(assignment, "approved")

        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.create_revision(1, snapshot)
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.assign(revision, 11, "reviewer")
        with self.assertRaises(errors.UniqueViolation), self.db.transaction():
            self.decide(assignment, "rejected")
        for invalid in ({"items": []}, {"schema_version": 1.5, "items": []}, {"schema_version": 1}):
            with self.subTest(snapshot=invalid):
                with self.assertRaises(errors.CheckViolation), self.db.transaction():
                    self.create_revision(2, invalid)

        event = """
            INSERT INTO procurement_events (request_id, revision_id, event_type)
            VALUES (%s, %s, 'submitted')
        """
        self.db.execute(event, (self.request_id, revision))
        other_request = self.create_request(project_id=2)
        with self.assertRaises(errors.ForeignKeyViolation), self.db.transaction():
            self.db.execute(event, (other_request, revision))

    def test_history_tables_reject_updates_and_deletes(self):
        revision = self.create_revision(1, self.snapshot("10.000"))
        assignment = self.assign(revision, 11, "reviewer")
        decision = self.decide(assignment, "approved")
        for table, row_id in (
            ("request_revisions", revision),
            ("revision_assignments", assignment),
            ("request_decisions", decision),
        ):
            with self.subTest(table=table):
                target = sql.Identifier(table)
                with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
                    self.db.execute(sql.SQL("UPDATE {} SET id = DEFAULT WHERE id = %s").format(target), (row_id,))
                with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
                    self.db.execute(sql.SQL("DELETE FROM {} WHERE id = %s").format(target), (row_id,))

    def test_runtime_cannot_change_schema_or_assume_the_migration_role(self):
        for command in (
            "CREATE TABLE public.role_test (id integer)",
            "ALTER TABLE procurement_requests ADD COLUMN role_test integer",
            "SET LOCAL ROLE procurement_migrator",
            "SELECT * FROM alembic_version",
        ):
            with self.subTest(command=command):
                with self.assertRaises(errors.InsufficientPrivilege), self.db.transaction():
                    self.db.execute(command)

    def create_request(self, project_id):
        return self.db.execute("""
            INSERT INTO procurement_requests
                (openproject_project_id, openproject_work_package_id, requester_user_id, title)
            VALUES (%s, %s, 7, 'Cement order') RETURNING id
        """, (project_id, 40 + project_id)).fetchone()[0]

    def create_revision(self, number, snapshot):
        return self.db.execute("""
            INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
            VALUES (%s, %s, %s, 7) RETURNING id
        """, (self.request_id, number, Jsonb(snapshot))).fetchone()[0]

    def assign(self, revision, user, stage):
        return self.db.execute("""
            INSERT INTO revision_assignments (revision_id, openproject_user_id, stage)
            VALUES (%s, %s, %s) RETURNING id
        """, (revision, user, stage)).fetchone()[0]

    def decide(self, assignment, outcome):
        return self.db.execute("""
            INSERT INTO request_decisions (revision_assignment_id, outcome)
            VALUES (%s, %s) RETURNING id
        """, (assignment, outcome)).fetchone()[0]

    @staticmethod
    def snapshot(quantity, title="Cement order"):
        return {
            "schema_version": 1,
            "title": title,
            "items": [{"description": "Cement", "quantity": quantity, "unit": "bag"}],
        }
