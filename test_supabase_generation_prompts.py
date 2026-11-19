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
        query = parse_qs(urlsplit(send.call_args.args[0].full_url).query)
        self.assertEqual(query["active"], ["eq.true"])
        self.assertIn("instructions", query["select"][0])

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
        self.assertIn("challenge_generation_failures", request.full_url)


if __name__ == "__main__":
    unittest.main()