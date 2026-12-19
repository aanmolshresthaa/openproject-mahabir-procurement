import hashlib
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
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
PATH = "/internal/v1/work-packages/41/requests"


class DraftTests(unittest.TestCase):
    def setUp(self):
        self.db = psycopg.connect(os.environ["DATABASE_URL"], connect_timeout=5, row_factory=dict_row)
        self.addCleanup(self.db.close)
        target = self.db.execute("SELECT current_database() AS name, current_user AS username").fetchone()
        self.assertEqual(target, {"name": "procurement_dev", "username": "procurement_app"})
        self.enterContext(patch.dict(os.environ, {
            "MAHABIR_PROCUREMENT_CONTEXT_KEY": KEY,
            "MAHABIR_OPENPROJECT_INSTANCE": "test-host",
        }))
        self.enterContext(patch("app.drafts.database_call", side_effect=self.run_in_fixture_transaction))
        self.client = self.enterContext(TestClient(app))
        self.payload = {"title": "Cement order", "items": [
            {"description": "Cement", "quantity": "2.125", "unit": "bag", "estimated_unit_rate": "1.32"},
        ]}

    def test_create_list_and_detail_reuse_receipt_without_duplicate_rows(self):
        key = uuid4().hex
        created = self.create(self.payload, key)
        self.assertEqual(created.status_code, 201)
        saved = created.json()
        self.assertEqual(saved["estimated_total"], "2.81")
        self.assertEqual(saved["requester_user_id"], 7)
        self.assertEqual(self.create(self.payload, key).json(), saved)
        self.assertEqual(self.create({**self.payload, "title": "Different"}, key).status_code, 409)
        self.assertEqual(self.create(self.payload, key, work_package=42).status_code, 409)

        second = self.create(self.payload, uuid4().hex).json()
        self.assertNotEqual(saved["id"], second["id"])
        self.assertEqual(self.detail(saved["id"]).json(), saved)
        self.assertEqual(self.detail(saved["id"], actor=8).status_code, 404)
        self.assertEqual(self.detail(saved["id"], project=2).status_code, 404)
        self.assertEqual(self.detail(saved["id"], work_package=42).status_code, 404)
        owner_list = self.send("GET", PATH, "list_requests").json()["requests"]
        self.assertEqual([row["id"] for row in owner_list if row["id"] in {saved["id"], second["id"]}],
                         [second["id"], saved["id"]])
        for list_scope in ({"actor": 8}, {"project": 2}):
            outsider_list = self.send("GET", PATH, "list_requests", **list_scope).json()["requests"]
            self.assertNotIn(saved["id"], [row["id"] for row in outsider_list])
        event_count = self.db.execute("""
            SELECT count(*) AS total FROM procurement_events WHERE request_id = %s AND event_type = 'draft_created'
        """, (saved["id"],)).fetchone()
        self.assertEqual(event_count["total"], 1)

    def test_invalid_item_and_unsigned_changes_fail_before_writing(self):
        key = uuid4().hex
        self.assertEqual(self.client.post(PATH, json=self.payload).status_code, 401)
        self.assertEqual(self.create({**self.payload, "requester_user_id": 8}, key).status_code, 422)
        for quantity in ("0", "-1", "1.2345", "100000000000", "NaN", 2):
            with self.subTest(quantity=quantity):
                payload = {"items": [{**self.payload["items"][0], "quantity": quantity}]}
                self.assertEqual(self.create(payload, key).status_code, 422)
        self.assertEqual(self.send("POST", PATH, "create_draft", self.payload, retry_key=key,
                                   body_sha256="0" * 64).status_code, 401)
        self.assertEqual(self.create(self.payload, key).status_code, 201)

    def test_submitted_read_uses_snapshot_and_cursor_is_signed(self):
        draft = self.create(self.payload, uuid4().hex).json()
        request_id = draft["id"]
        snapshot = {"schema_version": 1, "title": "Submitted title", "items": [
            {"description": "Published cement", "quantity": "3.000", "unit": "bag"},
        ]}
        self.db.execute("""
            INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
            VALUES (%s, 1, %s, 7)
        """, (request_id, Jsonb(snapshot)))
        self.db.execute("UPDATE procurement_requests SET status = 'changes_requested' WHERE id = %s", (request_id,))
        result = self.detail(request_id, actor=8).json()
        self.assertEqual(result["title"], "Submitted title")
        self.assertEqual(result["items"][0]["description"], "Published cement")
        self.assertIsNone(result["estimated_total"])
        rows = self.send("GET", PATH, "list_requests", actor=8).json()["requests"]
        self.assertIn("Submitted title", [row["title"] for row in rows if row["id"] == request_id])
        cursor_path = f"{PATH}?before_id={request_id}"
        self.assertEqual(self.send("GET", cursor_path, "list_requests", query="").status_code, 401)
        page = self.send("GET", cursor_path, "list_requests").json()["requests"]
        self.assertTrue(all(row["id"] < request_id for row in page))

    def test_edit_saves_once_rejects_stale_writes_and_records_history(self):
        created = self.create(self.payload, uuid4().hex).json()
        request_id = created["id"]
        path = f"{PATH}/{request_id}/draft"
        token_scope = {"procurement_request_id": request_id}
        body = {"title": "Updated order", "items": [{**self.payload["items"][0], "quantity": "8"}], "lock_version": 1}
        key = uuid4().hex

        self.assertEqual(self.send("GET", path, "read_draft", **token_scope).json(), created)
        self.assertEqual(self.send("GET", path, "read_draft", actor=8, **token_scope).status_code, 404)
        self.assertEqual(self.send("PUT", path, "edit_draft", body, actor=8, retry_key=key, **token_scope).status_code, 404)
        self.assertEqual(self.send("PUT", path, "edit_draft", body, project=2, retry_key=key, **token_scope).status_code, 404)
        invalid = {**body, "items": []}
        self.assertEqual(self.send("PUT", path, "edit_draft", invalid, retry_key=key, **token_scope).status_code, 422)
        self.assertEqual(self.detail(request_id).json(), created)

        saved = self.send("PUT", path, "edit_draft", body, retry_key=key, **token_scope)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["lock_version"], 2)
        self.assertEqual(saved.json()["items"][0]["quantity"], "8.000")
        self.assertEqual(self.detail(request_id).json(), saved.json())
        self.assertEqual(self.send("PUT", path, "edit_draft", body, retry_key=key, **token_scope).json(), saved.json())
        self.assertEqual(self.send("PUT", path, "edit_draft", {**body, "title": "Other"},
                                   retry_key=key, **token_scope).status_code, 409)
        stale = self.send("PUT", path, "edit_draft", body, retry_key=uuid4().hex, **token_scope)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["detail"]["lock_version"], 2)
        events = self.db.execute("""
            SELECT details FROM procurement_events WHERE request_id = %s AND event_type = 'draft_edited'
        """, (request_id,)).fetchall()
        self.assertEqual(events, [{"details": {"before": created, "after": saved.json()}}])

        self.db.execute("UPDATE procurement_requests SET status = 'in_review' WHERE id = %s", (request_id,))
        self.assertEqual(self.send("PUT", path, "edit_draft", {**body, "lock_version": 2},
                                   retry_key=uuid4().hex, **token_scope).status_code, 409)

    def test_returned_draft_changes_do_not_change_the_submitted_snapshot(self):
        selected = {"user_id": 8, "stage": "reviewer"}
        created = self.create({**self.payload, "assignments": [selected]}, uuid4().hex).json()
        request_id = created["id"]
        snapshot = {"schema_version": 1, "title": "Submitted title", "items": self.payload["items"]}
        revision = self.db.execute("""
            INSERT INTO request_revisions (request_id, revision_number, snapshot, submitted_by_user_id)
            VALUES (%s, 1, %s, 7)
            RETURNING id
        """, (request_id, Jsonb(snapshot))).fetchone()
        self.db.execute("""
            INSERT INTO revision_assignments (revision_id, openproject_user_id, stage)
            VALUES (%s, %s, %s)
        """, (revision["id"], selected["user_id"], selected["stage"]))
        self.db.execute("UPDATE procurement_requests SET status = 'changes_requested' WHERE id = %s", (request_id,))

        path = f"{PATH}/{request_id}/draft"
        token_scope = {"procurement_request_id": request_id}
        edit = {**self.payload, "title": "Private working copy", "lock_version": 1, "assignments": []}
        saved = self.send("PUT", path, "edit_draft", edit, retry_key=uuid4().hex, **token_scope)
        self.assertEqual(saved.status_code, 200)
        self.assertEqual(saved.json()["assignments"], [])
        self.assertEqual(self.send("GET", path, "read_draft", **token_scope).json()["title"], "Private working copy")
        self.assertEqual(self.send("GET", path, "read_draft", actor=8, **token_scope).status_code, 404)
        submitted = self.detail(request_id, actor=8).json()
        self.assertEqual(submitted["title"], "Submitted title")
        self.assertNotIn("assignments", submitted)
        frozen = self.db.execute("""
            SELECT openproject_user_id AS user_id, stage FROM revision_assignments WHERE revision_id = %s
        """, (revision["id"],)).fetchone()
        self.assertEqual(frozen, selected)

    def test_draft_assignments_persist_and_replace_without_changing_legacy_edits(self):
        assignments = [{"user_id": 8, "stage": stage} for stage in ("reviewer", "final_approver")]
        body = {**self.payload, "assignments": assignments}
        key = uuid4().hex
        response = self.create(body, key)
        self.assertEqual(response.status_code, 201)
        created = response.json()
        self.assertEqual(created["assignments"], assignments)
        self.assertEqual(self.create(body, key).json(), created)
        self.assertEqual(self.create({**body, "assignments": []}, key).status_code, 409)
        path = f"{PATH}/{created['id']}/draft"
        scope = {"procurement_request_id": created["id"]}

        old_client = {**self.payload, "lock_version": 1}
        legacy_edit = self.send("PUT", path, "edit_draft", old_client, retry_key=uuid4().hex, **scope)
        self.assertEqual(legacy_edit.json()["assignments"], assignments)
        replacement = [{"user_id": 9, "stage": "reviewer"}]
        edited = self.send("PUT", path, "edit_draft", {**self.payload, "lock_version": 2, "assignments": replacement},
                           retry_key=uuid4().hex, **scope)
        self.assertEqual(edited.json()["assignments"], replacement)
        self.assertEqual(self.send("GET", path, "read_draft", **scope).json(), edited.json())
        cleared = self.send("PUT", path, "edit_draft", {**self.payload, "lock_version": 3, "assignments": []},
                            retry_key=uuid4().hex, **scope)
        self.assertEqual(cleared.json()["assignments"], [])
        self.assertEqual(self.send("GET", path, "read_draft", **scope).json()["assignments"], [])

    def test_rejects_invalid_duplicate_and_self_assignments(self):
        valid = {"user_id": 8, "stage": "reviewer"}
        for invalid in (None, [{**valid, "user_id": True}], [{**valid, "user_id": 0}],
                        [{**valid, "user_id": "8"}], [{**valid, "stage": "manager"}],
                        [{**valid, "name": "Extra"}], [valid] * 51, [valid, valid],
                        [{**valid, "user_id": 7}], [{"user_id": 7, "stage": "final_approver"}]):
            with self.subTest(assignments=invalid):
                response = self.create({**self.payload, "assignments": invalid}, uuid4().hex)
                self.assertEqual(response.status_code, 422)
                self.assertEqual(response.json()["detail"][0]["loc"][0], "assignments")

    def test_replays_a_receipt_written_before_assignment_support(self):
        created = self.create(self.payload, uuid4().hex).json()
        legacy_response = {key: value for key, value in created.items() if key != "assignments"}
        legacy_body = {**self.payload, "items": [{**self.payload["items"][0], "note": None}]}
        key = uuid4().hex
        digest = hashlib.sha256(json.dumps([1, 41, legacy_body], sort_keys=True, separators=(",", ":")).encode()).hexdigest()
        self.db.execute("""
            INSERT INTO command_receipts (actor_user_id, command, retry_key, request_id, payload_sha256, response_status, response_body)
            VALUES (7, 'create_draft', %s, %s, %s, 201, %s)
        """, (key, created["id"], digest, Jsonb(legacy_response)))
        replay = self.create(self.payload, key)
        self.assertEqual(replay.status_code, 201)
        self.assertEqual(replay.json(), legacy_response)

    def test_submit_freezes_snapshot_and_assignments_and_replays_without_evidence(self):
        assignments = [
            {"user_id": 8, "stage": "reviewer"},
            {"user_id": 9, "stage": "reviewer"},
            {"user_id": 8, "stage": "final_approver"},
            {"user_id": 10, "stage": "final_approver"},
        ]
        request_id = self.create({**self.payload, "assignments": assignments}, uuid4().hex).json()["id"]
        evidence = [{**assignment, "email": "review@example.test" if assignment["stage"] == "reviewer"
                     else "approver@example.test"} for assignment in assignments]
        key = uuid4().hex

        submitted = self.submit(request_id, 1, evidence, key)
        self.assertEqual(submitted.status_code, 200)
        event_id = submitted.json()["notification_event_id"]
        result = {"id": request_id, "status": "in_review", "lock_version": 2, "revision_number": 1,
                  "notification_event_id": event_id}
        self.assertEqual(submitted.json(), result)
        replay = self.submit(request_id, 1, [], key)
        self.assertEqual(replay.status_code, 200)
        self.assertEqual(replay.json(), result)
        self.assertEqual(self.submit(request_id, 2, [], key).status_code, 409)
        self.assertEqual(self.submit(request_id, 1, evidence, uuid4().hex).status_code, 409)
        self.assertEqual(self.submit(request_id, 1, [], key, actor=8).status_code, 404)

        revisions = self.db.execute("""
            SELECT id, revision_number, snapshot, submitted_by_user_id FROM request_revisions WHERE request_id = %s
        """, (request_id,)).fetchall()
        self.assertEqual(len(revisions), 1)
        revision = revisions[0]
        self.assertEqual(revision["submitted_by_user_id"], 7)
        self.assertEqual(revision["snapshot"], {"schema_version": 1, "title": "Cement order", "estimated_total": "2.81",
                                               "items": [{**self.payload["items"][0], "position": 1, "note": None}]})
        frozen = self.db.execute("""
            SELECT openproject_user_id AS user_id, stage FROM revision_assignments WHERE revision_id = %s ORDER BY id
        """, (revision["id"],)).fetchall()
        self.assertEqual(frozen, assignments)
        notifications = self.db.execute("""
            SELECT e.id, e.revision_id, e.actor_user_id, e.event_type, i.purpose, i.recipient_address
            FROM procurement_events e JOIN email_delivery_intents i ON i.event_id = e.id
            WHERE e.request_id = %s
        """, (request_id,)).fetchall()
        self.assertEqual(notifications, [{"id": event_id, "revision_id": revision["id"], "actor_user_id": 7, "event_type": "submitted",
                                          "purpose": "review_required", "recipient_address": "review@example.test"}])
        self.assertEqual(self.detail(request_id, actor=8).json()["items"], revision["snapshot"]["items"])
        edit = self.send("PUT", f"{PATH}/{request_id}/draft", "edit_draft", {**self.payload, "lock_version": 2},
                         retry_key=uuid4().hex, procurement_request_id=request_id)
        self.assertEqual(edit.status_code, 409)

    def test_submit_rejects_incomplete_stale_or_unauthorized_requests(self):
        reviewer = {"user_id": 8, "stage": "reviewer"}
        approver = {"user_id": 9, "stage": "final_approver"}
        missing_approver = self.create({**self.payload, "assignments": [reviewer]}, uuid4().hex).json()["id"]
        self.assertEqual(self.submit(missing_approver, 1, [], uuid4().hex).status_code, 422)

        request_id = self.create({**self.payload, "assignments": [reviewer, approver]}, uuid4().hex).json()["id"]
        reviewer_evidence = {**reviewer, "email": "review@example.test"}
        approver_evidence = {**approver, "email": None}
        evidence = [reviewer_evidence, approver_evidence]
        self.assertEqual(self.client.post(f"{PATH}/{request_id}/submit", json={"lock_version": 1}).status_code, 401)
        self.assertEqual(self.submit(request_id, 1, evidence, uuid4().hex, project=2).status_code, 404)
        self.assertEqual(self.submit(request_id, 1, evidence, uuid4().hex, work_package=42).status_code, 404)
        stale = self.submit(request_id, 2, evidence, uuid4().hex)
        self.assertEqual(stale.status_code, 409)
        self.assertEqual(stale.json()["detail"]["lock_version"], 1)
        for invalid in ([], [reviewer_evidence], [*evidence, reviewer_evidence],
                        [{**reviewer_evidence, "user_id": 11}, approver_evidence],
                        [{**reviewer_evidence, "email": "\r\nBcc:other@example.test"}, approver_evidence],
                        [{**reviewer_evidence, "email": None}, approver_evidence]):
            with self.subTest(evidence=invalid):
                response = self.submit(request_id, 1, invalid, uuid4().hex)
                self.assertEqual(response.status_code, 422)
                self.assertNotIn("other@example.test", response.text)
        self.assertEqual(self.detail(request_id).json()["status"], "draft")
        self.assertEqual(self.detail(request_id).json()["lock_version"], 1)
        self.assertEqual(self.db.execute("SELECT id FROM request_revisions WHERE request_id = %s", (request_id,)).fetchall(), [])

    def test_resubmit_appends_a_revision_without_changing_the_previous_one(self):
        reviewer = {"user_id": 8, "stage": "reviewer"}
        approver = {"user_id": 9, "stage": "final_approver"}
        request_id = self.create({**self.payload, "assignments": [reviewer, approver]}, uuid4().hex).json()["id"]
        revision_path = f"{PATH}/{request_id}/revisions"
        revision_scope = {"procurement_request_id": request_id}
        draft_revision = self.send("GET", f"{revision_path}/1", "read_revision", **revision_scope)
        self.assertEqual(draft_revision.status_code, 404)
        first = self.submit(request_id, 1, [{**reviewer, "email": "first@example.test"}, {**approver, "email": None}],
                            uuid4().hex)
        self.assertEqual(first.status_code, 200)
        initial = self.read_review(request_id, actor=8).json()
        self.db.execute("""
            UPDATE procurement_requests SET status = 'changes_requested', lock_version = 3 WHERE id = %s
        """, (request_id,))
        replacement = {"user_id": 10, "stage": "reviewer"}
        edited = self.send("PUT", f"{PATH}/{request_id}/draft", "edit_draft",
                           {**self.payload, "title": "Revised order", "lock_version": 3, "assignments": [replacement, approver]},
                           retry_key=uuid4().hex, procurement_request_id=request_id)
        self.assertEqual(edited.status_code, 200)
        second = self.submit(request_id, 4, [{**replacement, "email": "second@example.test"}, {**approver, "email": None}],
                             uuid4().hex)
        self.assertEqual(second.status_code, 200)
        self.assertEqual(second.json()["revision_number"], 2)
        self.assertEqual(second.json()["lock_version"], 5)
        previous = self.send("GET", f"{revision_path}/1", "read_revision", actor=10, **revision_scope)
        self.assertEqual(previous.status_code, 200, previous.text)
        self.assertEqual(previous.json(), {
            "id": request_id, "title": "Cement order", "revision_number": 1,
            "items": initial["items"], "estimated_total": initial["estimated_total"],
        })
        current = self.send("GET", f"{revision_path}/2", "read_revision", actor=10, **revision_scope)
        self.assertEqual(current.status_code, 200, current.text)
        self.assertEqual(current.json()["title"], "Revised order")
        self.assertEqual(self.send("GET", f"{revision_path}/3", "read_revision", **revision_scope).status_code, 404)
        self.assertEqual(self.send("GET", f"{revision_path}/1", "read_revision", project=2, **revision_scope).status_code, 404)
        history = self.db.execute("""
            SELECT r.revision_number, r.snapshot ->> 'title' AS title, a.openproject_user_id AS reviewer,
                   e.event_type, i.recipient_address
            FROM request_revisions r
            JOIN revision_assignments a ON a.revision_id = r.id AND a.stage = 'reviewer'
            JOIN procurement_events e ON e.revision_id = r.id
            JOIN email_delivery_intents i ON i.event_id = e.id
            WHERE r.request_id = %s ORDER BY r.revision_number
        """, (request_id,)).fetchall()
        self.assertEqual(history, [
            {"revision_number": 1, "title": "Cement order", "reviewer": 8, "event_type": "submitted", "recipient_address": "first@example.test"},
            {"revision_number": 2, "title": "Revised order", "reviewer": 10, "event_type": "resubmitted", "recipient_address": "second@example.test"},
        ])

    def test_submit_rolls_back_if_recording_a_notification_fails(self):
        reviewer = {"user_id": 8, "stage": "reviewer"}
        approver = {"user_id": 9, "stage": "final_approver"}
        request_id = self.create({**self.payload, "assignments": [reviewer, approver]}, uuid4().hex).json()["id"]
        evidence = [{**reviewer, "email": "review@example.test"}, {**approver, "email": None}]
        key = uuid4().hex

        with patch("app.submission.REVIEW_PURPOSE", ""), self.assertRaises(psycopg.errors.CheckViolation):
            self.submit(request_id, 1, evidence, key)

        self.assertEqual(self.detail(request_id).json()["status"], "draft")
        self.assertEqual(self.detail(request_id).json()["lock_version"], 1)
        self.assertEqual(self.db.execute("SELECT id FROM request_revisions WHERE request_id = %s", (request_id,)).fetchall(), [])
        self.assertEqual(self.submit(request_id, 1, evidence, key).json()["revision_number"], 1)

    def test_all_reviewers_and_approvers_sign_separately_with_safe_replay(self):
        request_id = self.start_review([8, 9], [8, 10])
        valid_actions = ["approved", "changes_requested", "rejected"]
        ready = self.read_review(request_id, actor=8).json()
        self.assertEqual(ready["allowed_actions"], valid_actions)
        self.assertEqual(ready["stage"], "reviewer")
        self.assertEqual(self.read_review(request_id, actor=8, may_decide=False).json()["allowed_actions"], [])
        self.assertEqual(self.read_review(request_id, actor=10).json()["allowed_actions"], [])
        self.assertEqual(self.read_review(request_id, actor=8, project=2).status_code, 404)
        self.assertEqual(self.decision(request_id, 2, "final_approver", actor=10).status_code, 409)
        self.assertEqual(self.decision(request_id, 2, "reviewer", actor=10).status_code, 403)

        first = self.decision(request_id, 2, "reviewer", actor=8)
        self.assertEqual(first.status_code, 200)
        self.assertEqual(first.json()["status"], "in_review")
        self.assertEqual(first.json()["allowed_actions"], [])
        self.assertEqual(self.decision(request_id, 3, "reviewer", actor=8).status_code, 409)
        self.assertEqual(self.decision(request_id, 2, "reviewer", actor=9).status_code, 409)
        key = uuid4().hex
        recipients = [{"user_id": 8, "email": "dual@example.test"},
                      {"user_id": 10, "email": "final@example.test"},
                      {"user_id": 20, "email": "outsider@example.test"}]
        review = self.decision(request_id, 3, "reviewer", actor=9, key=key, recipients=recipients)
        self.assertEqual(review.status_code, 200)
        self.assertEqual(review.json()["status"], "reviewed")
        self.assertEqual(self.decision(request_id, 3, "reviewer", actor=9, key=key).json(), review.json())
        self.assertEqual(self.decision(request_id, 3, "reviewer", actor=9, key=key, may_decide=False).status_code, 403)
        self.assertEqual(self.read_review(request_id, actor=8).json()["allowed_actions"], valid_actions)
        self.assertEqual(self.decision(request_id, 4, "final_approver", actor=9).status_code, 403)
        self.assertEqual(self.decision(request_id, 4, "final_approver", actor=8).json()["status"], "reviewed")
        final = self.decision(request_id, 5, "final_approver", actor=10)
        self.assertEqual(final.status_code, 200)
        self.assertEqual(final.json()["status"], "approved")
        self.assertIsNone(final.json()["stage"])
        self.assertEqual(final.json()["allowed_actions"], [])

        counts = self.db.execute("""
            SELECT count(*) AS total FROM request_decisions d
            JOIN revision_assignments a ON a.id = d.revision_assignment_id
            JOIN request_revisions r ON r.id = a.revision_id WHERE r.request_id = %s
        """, (request_id,)).fetchone()
        self.assertEqual(counts["total"], 4)
        self.assertEqual(self.decision_notifications(request_id), [
            {"purpose": "final_approval_required", "recipient_address": "dual@example.test"},
            {"purpose": "final_approval_required", "recipient_address": "final@example.test"},
        ])

    def test_return_and_final_rejection_require_reason_and_preserve_revision_history(self):
        request_id = self.start_review([8], [9])
        invalid = self.decision(request_id, 2, "reviewer", actor=8, outcome="changes_requested", reason="  ")
        self.assertEqual(invalid.status_code, 422)
        returned = self.decision(request_id, 2, "reviewer", actor=8, outcome="changes_requested",
                                 reason="  Confirm quantity  ", recipients=[{"user_id": 7, "email": "owner@example.test"}])
        self.assertEqual(returned.status_code, 200)
        self.assertEqual(returned.json()["status"], "changes_requested")
        self.assertEqual(returned.json()["assignments"][0]["reason"], "Confirm quantity")
        draft_path = f"{PATH}/{request_id}/draft"
        draft = self.send("GET", draft_path, "read_draft", procurement_request_id=request_id).json()
        self.assertEqual(draft["change_request"], {"actor_user_id": 8, "reason": "Confirm quantity"})
        edit = {**self.payload, "lock_version": 3,
                "items": [{**self.payload["items"][0], "quantity": "8"}]}
        updated = self.send("PUT", draft_path, "edit_draft", edit,
                            procurement_request_id=request_id, retry_key=uuid4().hex)
        self.assertEqual(updated.status_code, 200)
        self.assertEqual(updated.json()["items"][0]["quantity"], "8.000")
        waiting = self.read_review(request_id, actor=8).json()
        self.assertEqual(waiting["revision_number"], 1)
        self.assertEqual(waiting["items"][0]["quantity"], "2.125")
        self.assertEqual(waiting["allowed_actions"], [])
        self.assertEqual(waiting["assignments"][0]["reason"], "Confirm quantity")
        evidence = [{"user_id": 8, "stage": "reviewer", "email": "review@example.test"},
                    {"user_id": 9, "stage": "final_approver", "email": None}]
        self.assertEqual(self.submit(request_id, 4, evidence, uuid4().hex).json()["revision_number"], 2)
        resubmitted = self.read_review(request_id, actor=8).json()
        self.assertEqual(resubmitted["items"][0]["quantity"], "8.000")
        self.assertTrue(all(assignment["outcome"] is None for assignment in resubmitted["assignments"]))
        self.assertEqual(self.decision(request_id, 5, "reviewer", actor=8).status_code, 409)
        self.assertEqual(self.decision(request_id, 5, "final_approver", actor=9, revision=2).status_code, 409)
        self.assertEqual(self.decision(request_id, 5, "reviewer", actor=8, revision=2).json()["status"], "reviewed")
        denied = self.decision(request_id, 6, "final_approver", actor=9, revision=2,
                               outcome="rejected", reason="Outside scope", recipients=[{"user_id": 7, "email": "bad"}])
        self.assertEqual(denied.status_code, 200)
        self.assertEqual(denied.json()["status"], "rejected")
        self.assertEqual(self.decision_notifications(request_id), [
            {"purpose": "changes_requested", "recipient_address": "owner@example.test"},
        ])
        events = self.db.execute("""
            SELECT r.revision_number, e.message, e.details -> 'missing_notification_user_ids' AS missing
            FROM procurement_events e JOIN request_revisions r ON r.id = e.revision_id
            WHERE e.request_id = %s AND e.event_type = 'decision_recorded' ORDER BY e.id
        """, (request_id,)).fetchall()
        self.assertEqual(events, [
            {"revision_number": 1, "message": "Confirm quantity", "missing": None},
            {"revision_number": 2, "message": None, "missing": [9]},
            {"revision_number": 2, "message": "Outside scope", "missing": [7]},
        ])

    def test_decision_rolls_back_with_failed_notification_and_rechecks_reviewed_state(self):
        request_id = self.start_review([8], [9])
        self.db.execute("UPDATE procurement_requests SET status = 'reviewed' WHERE id = %s", (request_id,))
        self.assertEqual(self.read_review(request_id, actor=9).json()["allowed_actions"], [])
        self.assertEqual(self.decision(request_id, 2, "final_approver", actor=9).status_code, 409)
        self.db.execute("UPDATE procurement_requests SET status = 'in_review' WHERE id = %s", (request_id,))
        key = uuid4().hex
        with patch("app.review.notification_for", return_value=("", ["review@example.test"], [])), \
                self.assertRaises(psycopg.errors.CheckViolation):
            self.decision(request_id, 2, "reviewer", actor=8, key=key)

        unchanged = self.read_review(request_id, actor=8).json()
        self.assertEqual(unchanged["status"], "in_review")
        self.assertEqual(unchanged["lock_version"], 2)
        self.assertIsNone(unchanged["assignments"][0]["outcome"])
        self.assertEqual(self.decision(request_id, 2, "reviewer", actor=8, key=key).json()["status"], "reviewed")

    def test_comments_follow_request_visibility_and_do_not_change_review_state(self):
        assignments = [{"user_id": 8, "stage": "reviewer"}, {"user_id": 9, "stage": "final_approver"}]
        created = self.create({**self.payload, "assignments": assignments}, uuid4().hex).json()
        request_id = created["id"]
        path = f"{PATH}/{request_id}"
        scope = {"procurement_request_id": request_id, "may_comment": True}
        private_comment = self.send("POST", f"{path}/comments", "add_comment", {"message": "Draft note"},
                                    retry_key=uuid4().hex, **{**scope, "may_comment": False})
        self.assertEqual(private_comment.status_code, 201, private_comment.text)
        self.assertIsNone(private_comment.json()["revision_number"])
        self.assertEqual(self.send("GET", f"{path}/timeline", "read_timeline", actor=8, **scope).status_code, 404)

        edit = self.send("PUT", f"{path}/draft", "edit_draft",
                         {**self.payload, "title": "New title", "lock_version": 1},
                         procurement_request_id=request_id, retry_key=uuid4().hex)
        self.assertEqual(edit.status_code, 200, edit.text)
        evidence = [{**assignment, "email": "qa@example.test"} for assignment in assignments]
        submitted = self.submit(request_id, 2, evidence, uuid4().hex)
        self.assertEqual(submitted.status_code, 200, submitted.text)
        approved = self.decision(request_id, 3, "reviewer", actor=8)
        self.assertEqual(approved.status_code, 200, approved.text)
        state_before = self.read_review(request_id, actor=8).json()

        key = uuid4().hex
        message = "<script>literal text</script>"
        payload = {"message": f"  {message}  "}
        for actor, member in [(10, True), (8, False)]:
            denied = self.send("POST", f"{path}/comments", "add_comment", payload, actor=actor,
                               retry_key=uuid4().hex, **{**scope, "may_comment": member})
            self.assertEqual(denied.status_code, 403, denied.text)
        for invalid in [{"message": " "}, {"message": "x" * 2001}, {"message": "hi", "actor_user_id": 7}]:
            result = self.send("POST", f"{path}/comments", "add_comment", invalid, actor=8,
                               retry_key=uuid4().hex, **scope)
            self.assertEqual(result.status_code, 422, result.text)

        comment = self.send("POST", f"{path}/comments", "add_comment", payload, actor=8, retry_key=key, **scope)
        replay = self.send("POST", f"{path}/comments", "add_comment", payload, actor=8, retry_key=key, **scope)
        conflict = self.send("POST", f"{path}/comments", "add_comment", {"message": "Different"},
                             actor=8, retry_key=key, **scope)
        self.assertEqual(comment.status_code, 201, comment.text)
        self.assertEqual(replay.status_code, 201, replay.text)
        self.assertEqual(comment.json(), replay.json())
        self.assertEqual(conflict.status_code, 409)
        self.assertEqual(comment.json()["message"], message)
        self.assertEqual(comment.json()["actor_user_id"], 8)
        self.assertEqual(comment.json()["revision_number"], 1)
        self.assertTrue(comment.json()["created_at"].endswith("Z"))
        self.assertEqual(self.read_review(request_id, actor=8).json(), state_before)

        reader = self.send("GET", f"{path}/timeline", "read_timeline", actor=10, **scope).json()
        self.assertFalse(reader["can_comment"])
        self.assertEqual([event["event_type"] for event in reader["events"]],
                         ["comment_added", "decision_recorded", "submitted", "draft_created"])
        self.assertEqual(reader["events"][1]["outcome"], "approved")
        owner = self.send("GET", f"{path}/timeline", "read_timeline", **scope).json()
        self.assertTrue(owner["can_comment"])
        self.assertIn(private_comment.json(), owner["events"])
        draft_edit = next(event for event in owner["events"] if event["event_type"] == "draft_edited")
        self.assertTrue(draft_edit["change_summary"]["title_changed"])
        self.assertNotIn("New title", json.dumps(draft_edit))
        for query in ["UPDATE procurement_events SET message = 'changed' WHERE id = %s",
                      "DELETE FROM procurement_events WHERE id = %s"]:
            with self.assertRaises(psycopg.errors.InsufficientPrivilege), self.db.transaction():
                self.db.execute(query, (comment.json()["id"],))

    def test_timeline_pages_by_event_id(self):
        request_id = self.start_review([8], [9])
        self.db.execute("""
            INSERT INTO procurement_events (request_id, actor_user_id, event_type)
            SELECT %s, 7, 'test_event' FROM generate_series(1, 51)
        """, (request_id,))
        path = f"{PATH}/{request_id}/timeline"
        scope = {"procurement_request_id": request_id, "may_comment": True}
        first = self.send("GET", path, "read_timeline", **scope).json()
        self.assertEqual(len(first["events"]), 50)
        cursor = first["next_before_id"]
        self.assertEqual(cursor, first["events"][-1]["id"])
        second = self.send("GET", f"{path}?before_id={cursor}", "read_timeline", **scope).json()
        self.assertEqual(len(second["events"]), 3)
        self.assertIsNone(second["next_before_id"])
        ids = [event["id"] for page in (first, second) for event in page["events"]]
        self.assertEqual(ids, sorted(set(ids), reverse=True))
        self.assertEqual(self.send("GET", f"{path}?before_id=0", "read_timeline", **scope).status_code, 422)

    def test_handoff_uses_one_frozen_intent_and_only_acceptance_marks_sent(self):
        for outcome in ("accepted", "failed", "unknown"):
            request_id = self.start_review([8], [9])
            self.assertEqual(self.decision(request_id, 2, "reviewer", actor=8).json()["status"], "reviewed")
            self.assertEqual(self.decision(request_id, 3, "final_approver", actor=9).json()["status"], "approved")
            path = f"{PATH}/{request_id}"
            scope = {"procurement_request_id": request_id}
            mailbox = {"recipient": "procurement@example.test"}
            denied = self.send("POST", f"{path}/handoff", "prepare_handoff", mailbox, actor=8, may_decide=True, **scope)
            self.assertEqual(denied.status_code, 403)
            prepared = self.send("POST", f"{path}/handoff", "prepare_handoff", mailbox, actor=9, may_decide=True, **scope)
            self.assertEqual(prepared.status_code, 200, prepared.text)
            event_id = prepared.json()["event_id"]
            self.assertEqual(self.detail(request_id).json()["status"], "approved")
            repeated = self.send("POST", f"{path}/handoff", "prepare_handoff", {"recipient": "different@example.test"},
                                 actor=9, may_decide=True, **scope)
            self.assertEqual(repeated.json(), prepared.json())

            claim_path = f"{path}/delivery-events/{event_id}/claim"
            self.assertEqual(self.send("POST", claim_path, "claim_delivery", actor=8, **scope).status_code, 404)
            claim = self.send("POST", claim_path, "claim_delivery", actor=9, **scope)
            self.assertEqual(claim.status_code, 200, claim.text)
            attempt, = claim.json()["attempts"]
            self.assertEqual(attempt["recipient"], mailbox["recipient"])
            self.assertEqual(attempt["revision_number"], 1)
            self.assertEqual(attempt["snapshot"]["items"][0]["quantity"], "2.125")
            self.assertEqual(self.send("POST", claim_path, "claim_delivery", actor=9, **scope).json()["attempts"], [])
            ack_path = f"{path}/delivery-attempts/{attempt['id']}/outcome"
            ack = self.send("POST", ack_path, "finish_delivery", {"outcome": outcome}, actor=9, **scope)
            self.assertEqual(ack.status_code, 200, ack.text)
            status = "sent" if outcome == "accepted" else "approved"
            self.assertEqual(ack.json(), {"status": status, "outcome": outcome})
            self.assertEqual(self.send("POST", ack_path, "finish_delivery", {"outcome": outcome},
                                       actor=9, **scope).json(), ack.json())
            self.assertEqual(self.detail(request_id).json()["status"], status)
            replay = self.send("POST", claim_path, "claim_delivery", actor=9, **scope).json()
            self.assertEqual(replay["attempts"], [])
            self.assertEqual(replay["outcomes"], [outcome])

    def test_final_approval_enqueues_once_and_worker_retries_only_confirmed_transient_failures(self):
        request_id = self.start_review([8], [9, 10])
        self.assertEqual(self.decision(request_id, 2, "reviewer", actor=8).json()["status"], "reviewed")
        path = f"{PATH}/{request_id}"
        scope = {"procurement_request_id": request_id}
        payload = {"revision_number": 1, "lock_version": 3, "stage": "final_approver", "outcome": "approved",
                   "notification_recipients": [], "handoff_recipient": "configured@example.test"}
        first = self.send("POST", f"{path}/decision", "decide_request", payload, actor=9,
                          may_decide=True, retry_key=uuid4().hex, **scope)
        self.assertEqual(first.json()["status"], "reviewed")
        self.assertFalse(first.json()["handoff_prepared"])
        key = uuid4().hex
        payload["lock_version"] = 4
        final = self.send("POST", f"{path}/decision", "decide_request", payload, actor=10,
                          may_decide=True, retry_key=key, **scope)
        self.assertEqual(final.json()["status"], "approved")
        self.assertTrue(final.json()["handoff_prepared"])
        self.assertEqual(final.json()["handoff_state"], "queued")
        self.assertFalse(final.json()["can_handoff"])
        self.assertEqual(self.send("POST", f"{path}/decision", "decide_request", payload, actor=10,
                                   may_decide=True, retry_key=key, **scope).json(), final.json())
        handoffs = self.db.execute("""
            SELECT id FROM procurement_events WHERE request_id = %s AND event_type = 'handoff_requested'
        """, (request_id,)).fetchall()
        event, = handoffs
        due_path = "/internal/v1/delivery/due"
        self.assertEqual(self.send("GET", due_path, "list_due_deliveries", actor=10).status_code, 401)

        def due():
            result = self.send("GET", due_path, "list_due_deliveries", actor="delivery-worker")
            self.assertEqual(result.status_code, 200, result.text)
            return event["id"] in [item["event_id"] for item in result.json()["events"]]

        claim_path = f"{path}/delivery-events/{event['id']}/retry-claim"

        def claim():
            response = self.send("POST", claim_path, "retry_delivery", actor=10, **scope)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()["attempts"]

        def finish(attempt, outcome):
            response = self.send("POST", f"{path}/delivery-attempts/{attempt['id']}/outcome", "finish_delivery",
                                 {"outcome": outcome}, actor=10, **scope)
            self.assertEqual(response.status_code, 200, response.text)
            return response.json()

        self.assertTrue(due())
        attempt, = claim()
        self.assertEqual(attempt["recipient"], "configured@example.test")
        self.assertEqual(finish(attempt, "retryable_failure"), {"status": "approved", "outcome": "failed"})
        self.assertEqual(self.read_review(request_id, actor=10).json()["handoff_state"], "retry_scheduled")
        self.assertFalse(due())
        self.assertEqual(claim(), [])
        from app.delivery import RETRY_DUE
        immediate = RETRY_DUE.replace("30 seconds", "0 seconds").replace("2 minutes", "0 seconds")
        with patch("app.delivery.RETRY_DUE", immediate):
            self.assertTrue(due())
            retry, = claim()
            self.assertEqual(retry["snapshot"], attempt["snapshot"])
            self.assertEqual(claim(), [])
            self.assertEqual(finish(retry, "unknown"), {"status": "approved", "outcome": "unknown"})
            self.assertEqual(self.read_review(request_id, actor=10).json()["handoff_state"], "needs_attention")
            self.assertFalse(due())
            self.assertEqual(claim(), [])

    def test_attachments_are_private_until_submission_and_remain_in_the_old_revision(self):
        storage = self.enterContext(TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"MAHABIR_ATTACHMENT_ROOT": storage}))
        assignments = [{"user_id": 8, "stage": "reviewer"}, {"user_id": 9, "stage": "final_approver"}]
        request_id = self.create({**self.payload, "assignments": assignments}, uuid4().hex).json()["id"]
        path = f"{PATH}/{request_id}/attachments"
        scope = {"procurement_request_id": request_id}
        content = b"binary \x00\xff\r\n"
        upload = {"size_bytes": len(content), "filename": "sample <1>.bin", "lock_version": 1,
                  "retry_key": uuid4().hex, **scope}
        self.assertEqual(self.send("POST", path, "upload_attachment", actor=8, raw=content, **upload).status_code, 404)
        with patch("app.attachments.MAX_BYTES", len(content) - 1):
            self.assertEqual(self.send("POST", path, "upload_attachment", raw=content, **upload).status_code, 413)
        response = self.send("POST", path, "upload_attachment", raw=content, **upload)
        self.assertEqual(response.status_code, 201, response.text)
        saved = response.json()
        self.assertEqual(saved["lock_version"], 2)
        self.assertEqual(self.send("POST", path, "upload_attachment", raw=content, **upload).json(), saved)
        self.assertEqual(len(list(Path(storage).iterdir())), 1)
        self.assertEqual(self.send("GET", f"{path}?revision=draft", "list_attachments", actor=8, **scope).status_code, 404)
        evidence = [{**assignment, "email": "qa@example.test"} for assignment in assignments]
        self.assertEqual(self.submit(request_id, 1, evidence, uuid4().hex).status_code, 409)
        self.assertEqual(self.submit(request_id, 2, evidence, uuid4().hex).status_code, 200)
        filename = f"{path}/{saved['id']}"
        result = self.send("GET", f"{filename}?revision=1", "download_attachment", actor=8, **scope)
        self.assertEqual(result.content, content)
        self.assertEqual(result.headers["content-type"], "application/octet-stream")
        self.assertTrue(result.headers["content-disposition"].startswith("attachment;"))
        self.assertEqual(self.send("GET", f"{filename}?revision=1", "download_attachment", project=2, **scope).status_code, 404)

        self.assertEqual(self.decision(request_id, 3, "reviewer", actor=8,
                                       outcome="changes_requested", reason="Remove file").status_code, 200)
        removed = self.send("DELETE", filename, "remove_attachment", lock_version=4, **scope)
        self.assertEqual(removed.json(), {"lock_version": 5})
        self.assertEqual(self.send("GET", f"{path}?revision=draft", "list_attachments", **scope).json(), {"attachments": []})
        self.assertEqual(self.submit(request_id, 5, evidence, uuid4().hex).status_code, 200)
        self.assertEqual(self.send("GET", f"{filename}?revision=1", "download_attachment", actor=8, **scope).content, content)
        self.assertEqual(self.send("GET", f"{filename}?revision=2", "download_attachment", actor=8, **scope).status_code, 404)

    def start_review(self, reviewers, approvers):
        assignments = [{"user_id": user_id, "stage": stage}
                       for users, stage in ((reviewers, "reviewer"), (approvers, "final_approver")) for user_id in users]
        created = self.create({**self.payload, "assignments": assignments}, uuid4().hex)
        self.assertEqual(created.status_code, 201)
        request_id = created.json()["id"]
        evidence = [{**assignment, "email": f"user-{assignment['user_id']}@example.test"} for assignment in assignments]
        self.assertEqual(self.submit(request_id, 1, evidence, uuid4().hex).status_code, 200)
        return request_id

    def read_review(self, request_id, actor, may_decide=True, **scope):
        return self.send("GET", f"{PATH}/{request_id}/review", "read_review", actor=actor,
                         procurement_request_id=request_id, may_decide=may_decide, **scope)

    def decision(self, request_id, version, stage, actor, outcome="approved", reason=None,
                 recipients=None, key=None, revision=1, may_decide=True):
        return self.send("POST", f"{PATH}/{request_id}/decision", "decide_request", {
            "revision_number": revision, "lock_version": version, "stage": stage,
            "outcome": outcome, "reason": reason, "notification_recipients": recipients or [],
        }, actor=actor, procurement_request_id=request_id, retry_key=key or uuid4().hex, may_decide=may_decide)

    def decision_notifications(self, request_id):
        return self.db.execute("""
            SELECT i.purpose, i.recipient_address FROM email_delivery_intents i
            JOIN procurement_events e ON e.id = i.event_id
            WHERE e.request_id = %s AND e.event_type = 'decision_recorded' ORDER BY i.id
        """, (request_id,)).fetchall()

    def run_in_fixture_transaction(self, _database_url, action, *args):
        with self.db.transaction():
            return action(self.db, *args)

    def create(self, payload, retry_key, work_package=41):
        path = f"/internal/v1/work-packages/{work_package}/requests"
        return self.send("POST", path, "create_draft", payload, work_package=work_package, retry_key=retry_key)

    def detail(self, request_id, actor=7, project=1, work_package=41):
        path = f"/internal/v1/work-packages/{work_package}/requests/{request_id}"
        return self.send("GET", path, "request_detail", actor=actor, project=project, work_package=work_package,
                         procurement_request_id=request_id)

    def submit(self, request_id, version, evidence, retry_key, work_package=41, **scope):
        path = f"/internal/v1/work-packages/{work_package}/requests/{request_id}/submit"
        return self.send("POST", path, "submit_request", {"lock_version": version, "eligible_assignments": evidence},
                         work_package=work_package, retry_key=retry_key, procurement_request_id=request_id, **scope)

    def send(self, method, url, operation, payload=None, actor=7, project=1, work_package=41, raw=None, **extra):
        path, _, query = url.partition("?")
        body = raw if raw is not None else json.dumps(payload).encode() if payload is not None else b""
        now = int(time.time())
        token = jwt.encode({
            "iss": "mahabir-openproject", "aud": "mahabir-procurement", "source": "test-host",
            "sub": str(actor), "project_id": project, "work_package_id": work_package,
            "iat": now, "exp": now + 30, "jti": str(uuid4()), "operation": operation,
            "method": method, "path": path, "query": query, "body_sha256": hashlib.sha256(body).hexdigest(),
            **extra,
        }, KEY, algorithm="HS256")
        return self.client.request(method, url, content=body, headers={"Authorization": f"Bearer {token}"})
