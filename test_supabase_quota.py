import json
import os
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from urllib.request import Request
from uuid import uuid4

import supabase_quota as quota


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class SupabaseQuotaTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "SUPABASE_URL": "https://quota.example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test-only",
        }, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.identity = {"provider": "huggingface", "user_id": "student-1"}
        self.round_id = str(uuid4())
        self.operation_id = str(uuid4())

    def test_reservation_sends_scoped_operation_and_returns_balance(self):
        result = {"reserved": True, "units_limit": 10, "units_used": 3, "units_remaining": 7}
        with patch.object(quota, "urlopen", return_value=FakeResponse(json.dumps(result).encode())) as send:
            actual = quota.reserve_round_llm_quota(
                self.round_id, self.identity, "score_review", 2, self.operation_id
            )

        request = send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(request.full_url, "https://quota.example.supabase.co/rest/v1/rpc/reserve_round_llm_quota")
        self.assertEqual(payload["p_operation_id"], self.operation_id)
        self.assertEqual(payload["p_round_id"], self.round_id)
        self.assertEqual(payload["p_auth_provider"], "huggingface")
        self.assertEqual(payload["p_provider_user_id"], "student-1")
        self.assertEqual(payload["p_operation_type"], "score_review")
        self.assertEqual(payload["p_units"], 2)
        self.assertEqual(actual, result)
        self.assertNotIn("sb_secret_test-only", request.data.decode())

    def test_exhausted_and_duplicate_reservations_are_explicit_non_success(self):
        responses = [
            {"reserved": False, "reason": "quota_exhausted", "units_limit": 4, "units_used": 3},
            {"reserved": False, "reason": "duplicate_operation", "units_limit": 4, "units_used": 3},
        ]
        with patch.object(quota, "urlopen", side_effect=[FakeResponse(json.dumps(item).encode()) for item in responses]):
            exhausted = quota.reserve_round_llm_quota(self.round_id, self.identity, "score_review", 2, self.operation_id)
            duplicate = quota.reserve_round_llm_quota(self.round_id, self.identity, "score_review", 2, self.operation_id)
        self.assertEqual(exhausted["reason"], "quota_exhausted")
        self.assertEqual(duplicate["reason"], "duplicate_operation")
        self.assertFalse(exhausted["reserved"])
        self.assertFalse(duplicate["reserved"])

    def test_storage_failure_is_safe_and_does_not_expose_server_key(self):
        error = HTTPError("https://quota.example.supabase.co", 503, "down", {}, None)
        with patch.object(quota, "urlopen", side_effect=error):
            with self.assertRaises(quota.LLMQuotaStoreError) as caught:
                quota.reserve_round_llm_quota(self.round_id, self.identity, "chat", 1, self.operation_id)
        self.assertIn("503", str(caught.exception))
        self.assertNotIn("sb_secret_test-only", str(caught.exception))

    def test_quota_status_reads_existing_usage_or_round_default(self):
        existing = FakeResponse(b'[{"units_limit":10,"units_used":4}]')
        with patch.object(quota, "urlopen", return_value=existing):
            status = quota.get_round_llm_quota(self.round_id, self.identity)
        self.assertEqual(status["units_remaining"], 6)

        missing = FakeResponse(b"[]")
        default = FakeResponse(b'[{"quota_units_per_student":12}]')
        with patch.object(quota, "urlopen", side_effect=[missing, default]):
            status = quota.get_round_llm_quota(self.round_id, self.identity)
        self.assertEqual(status["units_limit"], 12)
        self.assertEqual(status["units_used"], 0)
        self.assertEqual(status["units_remaining"], 12)

    def test_score_review_claim_is_owner_scoped_and_operation_idempotent(self):
        result = {"claimed": True, "status": "processing", "units": 2}
        with patch.object(quota, "urlopen", return_value=FakeResponse(json.dumps(result).encode())) as send:
            actual = quota.claim_submission_score_review(
                "submission-123", self.identity, self.operation_id
            )
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["p_submission_id"], "submission-123")
        self.assertEqual(payload["p_auth_provider"], "huggingface")
        self.assertEqual(payload["p_provider_user_id"], "student-1")
        self.assertEqual(payload["p_operation_id"], self.operation_id)
        self.assertEqual(actual, result)

    def test_score_review_completion_sends_only_advisory_fields(self):
        result = {"completed": True}
        with patch.object(quota, "urlopen", return_value=FakeResponse(json.dumps(result).encode())) as send:
            actual = quota.complete_submission_score_review(
                "submission-123", self.identity, 120, "Review explanation"
            )
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["p_score"], 100)
        self.assertEqual(payload["p_explanation"], "Review explanation")
        self.assertEqual(actual, result)


if __name__ == "__main__":
    unittest.main()