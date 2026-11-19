import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import supabase_history as history


class FakeResponse:
    def __init__(self, body):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class SupabaseHistoryTests(unittest.TestCase):
    def setUp(self):
        self.environment = patch.dict(os.environ, {
            "SUPABASE_URL": "https://history.example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test-only",
        }, clear=False)
        self.environment.start()
        self.addCleanup(self.environment.stop)
        self.identity = {"provider": "huggingface", "user_id": "student-1"}

    def test_history_queries_are_owner_scoped_and_select_summaries_only(self):
        attempts = [{"workspace_id": "attempt-1", "status": "in_progress"}]
        submissions = [{"submission_id": "submission-1", "workspace_id": "attempt-1"}]
        responses = [
            FakeResponse(json.dumps(attempts).encode()),
            FakeResponse(json.dumps(submissions).encode()),
        ]
        with patch.object(history, "urlopen", side_effect=responses) as send:
            result = history.get_student_history(self.identity, 12)

        self.assertEqual(result, {"attempts": attempts, "submissions": submissions})
        self.assertEqual(send.call_count, 2)
        for request in (call.args[0] for call in send.call_args_list):
            query = parse_qs(urlsplit(request.full_url).query)
            self.assertEqual(query["auth_provider"], ["eq.huggingface"])
            self.assertEqual(query["provider_user_id"], ["eq.student-1"])
            self.assertEqual(query["course_id"], ["eq.local"])
            self.assertEqual(query["limit"], ["12"])
            self.assertNotIn("payload", query["select"][0])
            self.assertNotIn("review_report", query["select"][0])

    def test_history_returns_none_when_supabase_is_not_configured(self):
        with patch.dict(os.environ, {"SUPABASE_URL": "", "SUPABASE_SECRET_KEY": "", "SUPABASE_SERVICE_ROLE_KEY": ""}):
            self.assertIsNone(history.get_student_history(self.identity))

    def test_instructor_dashboard_scopes_rounds_and_activity_to_course_and_publisher(self):
        round_id = "round-1"
        responses = [
            FakeResponse(json.dumps([{
                "round_id": round_id, "repo_url": "https://github.com/acme/demo",
                "target_file": "main.py", "status": "open", "published_by": "huggingface:teacher-1",
            }]).encode()),
            FakeResponse(json.dumps([{
                "round_id": round_id, "auth_provider": "google", "provider_user_id": "student-1",
                "student_name": "Learner", "status": "submitted", "submission_count": 1,
            }]).encode()),
            FakeResponse(json.dumps([{
                "round_id": round_id, "auth_provider": "google", "provider_user_id": "student-1",
                "total_score": 88, "passed_tests": 4, "total_tests": 5,
            }]).encode()),
        ]
        with patch.dict(os.environ, {"COURSE_ID": "course-7"}), patch.object(
            history, "urlopen", side_effect=responses
        ) as send:
            result = history.get_instructor_dashboard(
                {"provider": "huggingface", "user_id": "teacher-1"}
            )

        self.assertEqual(result["rounds"][0]["participants"][0]["latest_score"], 88)
        round_query = parse_qs(urlsplit(send.call_args_list[0].args[0].full_url).query)
        self.assertEqual(round_query["course_id"], ["eq.course-7"])
        self.assertEqual(round_query["published_by"], ["eq.huggingface:teacher-1"])
        for call in send.call_args_list[1:]:
            query = parse_qs(urlsplit(call.args[0].full_url).query)
            self.assertEqual(query["course_id"], ["eq.course-7"])
            self.assertNotIn("payload", query["select"][0])


if __name__ == "__main__":
    unittest.main()