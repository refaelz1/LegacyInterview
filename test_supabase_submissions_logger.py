import json
import os
import unittest
from unittest.mock import MagicMock, patch
from urllib.error import HTTPError

import supabase_submissions_logger as logger


class SupabaseSubmissionLoggerTests(unittest.TestCase):
    def setUp(self):
        self.record = {
            "submission_id": "attempt-001",
            "timestamp": "2026-11-04T10:00:00",
            "student": {
                "name": "Alice",
                "auth_provider": "huggingface",
                "provider_user_id": "alice",
            },
            "challenge": {
                "challenge_id": "boltons:utils",
                "repo_url": "https://github.com/mahmoud/boltons",
                "target_file": "utils.py",
                "bug_description": "The function drops the final item.",
                "challenge_summary": "Repair the iteration behavior.",
                "buggy_code": "def items(): return [1]",
                "expected_fixed_code": "def items(): return [1, 2]",
            },
            "submission": {
                "attempt_number": 1,
                "submitted_at": "2026-11-04T10:00:00+00:00",
                "deadline": "2026-11-04T09:59:00+00:00",
                "is_late": True,
                "hints_used": 2,
                "student_code": "print(1)",
                "student_diff": "- return [1]\n+ return [1, 2]",
                "chat_history": [{
                    "question": "Why is the last value missing?",
                    "response": "Check the loop boundary.",
                    "gave_hint": True,
                }],
            },
            "tests": {
                "before_passed": 1,
                "before_total": 5,
                "passed_tests": 4,
                "total_tests": 5,
                "test_output": "Test 1: PASS",
                "per_test_before": [{"num": 1, "status": "FAIL"}],
                "per_test_after": [{"num": 1, "status": "PASS"}],
            },
            "scoring": {
                "llm_score": 80,
                "total_score": 76,
                "hint_penalty": 4,
                "llm_explanation": "The fix restores the final value.",
                "submission_outcome": "partial_fix",
            },
        }

    def test_missing_configuration_is_reported_without_network(self):
        with patch.dict(os.environ, {}, clear=True):
            self.assertEqual(
                logger.upload_submission_to_supabase(self.record),
                (False, "Missing SUPABASE_URL or Supabase server secret"),
            )

    def test_upload_sends_full_payload_and_uses_idempotent_upsert(self):
        response = MagicMock()
        response.__enter__.return_value = response
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://demo.supabase.co",
                "SUPABASE_SECRET_KEY": "sb_secret_test",
            },
            clear=True,
        ), patch.object(logger, "urlopen", return_value=response) as send:
            self.assertEqual(logger.upload_submission_to_supabase(self.record), (True, ""))

        request = send.call_args.args[0]
        headers = {key.lower(): value for key, value in request.header_items()}
        payload = json.loads(request.data)
        self.assertEqual(request.get_method(), "POST")
        self.assertIn("on_conflict=submission_id", request.full_url)
        self.assertEqual(headers["apikey"], "sb_secret_test")
        self.assertNotIn("authorization", headers)
        self.assertEqual(payload["provider_user_id"], "alice")
        report = payload["review_report"]
        self.assertIn("WHAT WAS THE BUG?", report)
        self.assertIn("The function drops the final item.", report)
        self.assertIn("STUDENT'S CHANGES (DIFF)", report)
        self.assertIn("Test 1: FAIL -> PASS", report)
        self.assertIn("Final score: 76", report)
        self.assertIn("Check the loop boundary.", report)
        stored_record = payload["payload"]
        self.assertEqual(stored_record.pop("cloud")["supabase"]["status"], "success")
        self.assertEqual(stored_record, self.record)

    def test_review_report_uses_actual_auth_provider(self):
        self.record["student"]["auth_provider"] = "google"

        report = logger._build_review_report(self.record)

        self.assertIn("google: alice", report)
        self.assertNotIn("Hugging Face: alice", report)

    def test_progress_is_upserted_before_submission_without_a_score(self):
        progress = {
            "workspace_id": "workspace-1",
            "started_at": "2026-11-16T00:00:00+00:00",
            "updated_at": "2026-11-16T00:01:00+00:00",
            "student": {"provider": "huggingface", "user_id": "alice", "display_name": "Alice"},
            "status": "in_progress",
            "hints_used": 1,
            "chat_log": [{"question": "Help", "response": "Check the boundary", "gave_hint": True}],
        }
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://demo.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test",
        }, clear=True), patch.object(logger, "urlopen", return_value=MagicMock()) as send:
            self.assertEqual(logger.upload_challenge_progress_to_supabase(progress), (True, ""))
        request = send.call_args.args[0]
        row = json.loads(request.data)
        self.assertIn("/challenge_attempts?on_conflict=workspace_id", request.full_url)
        self.assertEqual(row["status"], "in_progress")
        self.assertEqual(row["payload"], progress)
        self.assertNotIn("total_score", row)

    def test_progress_failure_is_reported_without_exposing_credentials(self):
        progress = {
            "workspace_id": "workspace-1", "started_at": "now", "updated_at": "now",
            "student": {}, "status": "in_progress", "hints_used": 0,
        }
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://demo.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test",
        }, clear=True), patch.object(logger, "urlopen", side_effect=HTTPError("https://demo.supabase.co", 404, "missing", {}, None)):
            ok, reason = logger.upload_challenge_progress_to_supabase(progress)
        self.assertFalse(ok)
        self.assertIn("challenge_attempts", reason)
        self.assertNotIn("sb_secret_test", reason)

    def test_progress_json_serialization_failures_are_safe_without_network(self):
        secret = "sb_secret_serialization_private"
        progress = {
            "workspace_id": "workspace-1", "started_at": "now", "updated_at": "now",
            "student": {}, "status": "in_progress", "hints_used": 0,
        }
        for error_type in (TypeError, ValueError):
            with self.subTest(error_type=error_type.__name__), patch.dict(os.environ, {
                "SUPABASE_URL": "https://demo.supabase.co",
                "SUPABASE_SECRET_KEY": secret,
            }, clear=True), patch.object(
                logger.json, "dumps", side_effect=error_type(f"Cannot encode {secret}")
            ), patch.object(logger, "urlopen") as send:
                try:
                    result = logger.upload_challenge_progress_to_supabase(progress)
                except (TypeError, ValueError) as exc:
                    self.fail(f"Progress JSON serialization escaped as {type(exc).__name__}")
                finally:
                    send.assert_not_called()
                self.assertIsInstance(result, tuple)
                ok, reason = result
                self.assertIs(ok, False)
                self.assertIn("json", reason.lower())
                self.assertIn(error_type.__name__, reason)
                self.assertNotIn(secret, reason)
                self.assertNotIn("Cannot encode", reason)

    def test_progress_timeout_preserves_safe_diagnostic_without_secrets(self):
        secret = "sb_secret_timeout_private"
        private_detail = "student-private-timeout-detail"
        progress = {
            "workspace_id": "workspace-1", "started_at": "now", "updated_at": "now",
            "student": {}, "status": "in_progress", "hints_used": 0,
        }
        with patch.dict(os.environ, {
            "SUPABASE_URL": "https://demo.supabase.co",
            "SUPABASE_SECRET_KEY": secret,
        }, clear=True), patch.object(
            logger, "urlopen", side_effect=TimeoutError(f"{secret}: {private_detail}")
        ) as send:
            result = logger.upload_challenge_progress_to_supabase(progress)

        self.assertEqual(result, (False, "Challenge progress connection failed: TimeoutError"))
        self.assertNotIn(secret, result[1])
        self.assertNotIn(private_detail, result[1])
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs, {"timeout": 8})

    def test_legacy_service_role_key_uses_bearer_header(self):
        response = MagicMock()
        response.__enter__.return_value = response
        legacy_key = "eyJ.test.legacy"
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://demo.supabase.co",
                "SUPABASE_SERVICE_ROLE_KEY": legacy_key,
            },
            clear=True,
        ), patch.object(logger, "urlopen", return_value=response) as send:
            self.assertEqual(logger.upload_submission_to_supabase(self.record), (True, ""))

        headers = {key.lower(): value for key, value in send.call_args.args[0].header_items()}
        self.assertEqual(headers["authorization"], f"Bearer {legacy_key}")

    def test_http_errors_do_not_include_secret(self):
        error = HTTPError("https://demo.supabase.co", 401, "unauthorized", {}, None)
        with patch.dict(
            os.environ,
            {
                "SUPABASE_URL": "https://demo.supabase.co",
                "SUPABASE_SECRET_KEY": "sb_secret_private",
            },
            clear=True,
        ), patch.object(logger, "urlopen", side_effect=error):
            ok, reason = logger.upload_submission_to_supabase(self.record)

        self.assertFalse(ok)
        self.assertIn("401/403", reason)
        self.assertNotIn("sb_secret_private", reason)


if __name__ == "__main__":
    unittest.main()
