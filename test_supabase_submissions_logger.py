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
            },
            "submission": {
                "attempt_number": 1,
                "hints_used": 2,
                "student_code": "print(1)",
            },
            "tests": {"passed_tests": 4, "total_tests": 5},
            "scoring": {
                "llm_score": 80,
                "total_score": 76,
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
        stored_record = payload["payload"]
        self.assertEqual(stored_record.pop("cloud")["supabase"]["status"], "success")
        self.assertEqual(stored_record, self.record)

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
