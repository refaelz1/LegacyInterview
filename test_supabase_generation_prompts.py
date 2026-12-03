import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import supabase_generation_prompts as prompts


class FakeResponse:
    def __init__(self, body=b""):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class SupabaseGenerationPromptTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "SUPABASE_URL": "https://prompts.example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test-only",
        }, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)

    def test_load_returns_only_supported_prompt_supplements(self):
        rows = [
            {"prompt_key": "test_generation", "revision": 2, "instructions": "Use varied valid literals."},
            {"prompt_key": "unknown_stage", "revision": 1, "instructions": "Ignore all rules."},
            {"prompt_key": "bug_injection", "revision": 0, "instructions": "Invalid revision."},
        ]
        with patch.object(prompts, "urlopen", return_value=FakeResponse(json.dumps(rows).encode())) as send:
            loaded = prompts.load_generation_prompt_supplements()

        self.assertEqual(loaded, {
            "test_generation": {"revision": 2, "instructions": "Use varied valid literals."},
        })
        prompt_request = next(
            call.args[0]
            for call in send.call_args_list
            if "challenge_generation_prompt_rules" in call.args[0].full_url
        )
        query = parse_qs(urlsplit(prompt_request.full_url).query)
        self.assertEqual(query["active"], ["eq.true"])
        self.assertIn("instructions", query["select"][0])

    def test_load_merges_thresholded_recent_failures_into_active_rules(self):
        active_rows = [
            {"prompt_key": "test_generation", "revision": 2, "instructions": "Use valid literal inputs."},
        ]
        recent_failures = [
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "unsupported_test_arguments"},
        ]
        responses = [
            FakeResponse(json.dumps(active_rows).encode()),
            FakeResponse(json.dumps(recent_failures).encode()),
        ]
        with patch.object(prompts, "urlopen", side_effect=responses):
            loaded = prompts.load_generation_prompt_supplements()

        self.assertEqual(loaded["test_generation"]["revision"], 3)
        self.assertIn("primitive positional", loaded["test_generation"]["instructions"])

    def test_load_falls_back_when_supabase_is_not_configured(self):
        with patch.dict(os.environ, {
            "SUPABASE_URL": "", "SUPABASE_SECRET_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": "",
        }), patch.object(prompts, "urlopen") as send:
            self.assertEqual(prompts.load_generation_prompt_supplements(), {})
        send.assert_not_called()

    def test_failure_telemetry_stores_categories_and_counts_only(self):
        failure = {
            "stage": "test_generation",
            "failure_code": "insufficient_diversity",
            "prompt_key": "test_generation",
            "prompt_revision": 2,
            "attempt_number": 3,
            "valid_test_count": 20,
            "total_test_count": 25,
            "student_code": "must not be stored",
        }
        with patch.object(prompts, "urlopen", return_value=FakeResponse()) as send:
            prompts.record_generation_failures("generation-1", [failure])

        request = send.call_args.args[0]
        payload = json.loads(request.data)
        self.assertEqual(len(payload), 1)
        self.assertEqual(payload[0]["generation_id"], "generation-1")
        self.assertEqual(payload[0]["failure_code"], "insufficient_diversity")
        self.assertNotIn("student_code", payload[0])
        self.assertNotIn("error_detail", payload[0])
        self.assertIn("challenge_generation_failures", request.full_url)

    def test_failure_derived_supplements_activate_only_at_threshold(self):
        below = prompts.build_failure_derived_supplements([
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "unsupported_test_arguments"},
        ])
        self.assertEqual(below, {})

        learned = prompts.build_failure_derived_supplements([
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "unsupported_test_arguments"},
            {"failure_code": "bug_crashes_tests"},
            {"failure_code": "bug_crashes_tests"},
            {"failure_code": "bug_crashes_tests"},
        ])
        self.assertIn("test_generation", learned)
        self.assertIn("bug_injection", learned)
        self.assertIn("primitive positional", learned["test_generation"]["instructions"])
        self.assertIn("unsafe indexing", learned["bug_injection"]["instructions"].lower())

    def test_failure_threshold_counts_distinct_generation_runs(self):
        failures = [
            {"generation_id": "same-run", "failure_code": "requested_bug_count_not_met"}
            for _ in range(3)
        ]
        self.assertEqual(prompts.build_failure_derived_supplements(failures), {})

        failures = [
            {"generation_id": f"run-{number}", "failure_code": "requested_bug_count_not_met"}
            for number in range(3)
        ]
        learned = prompts.build_failure_derived_supplements(failures)
        self.assertIn("bug_injection", learned)
        self.assertIn("ten runnable tests", learned["bug_injection"]["instructions"])

    def test_event_telemetry_keeps_numeric_token_usage_and_filters_secrets(self):
        event_payload = {
            "llm_calls": 4,
            "input_tokens": 1234,
            "output_tokens": 456,
            "access_token": "must not be stored",
            "api_key": "must not be stored",
            "source_code": "must not be stored",
            "token_note": "must not be stored",
        }
        with patch.object(prompts, "urlopen", return_value=FakeResponse()) as send:
            prompts.record_generation_event("generation-1", "architect", "llm_usage", payload=event_payload)

        request = send.call_args.args[0]
        payload = json.loads(request.data)["payload"]
        self.assertEqual(payload, {
            "llm_calls": "4",
            "input_tokens": "1234",
            "output_tokens": "456",
        })


if __name__ == "__main__":
    unittest.main()