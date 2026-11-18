import json
import os
import unittest
from unittest.mock import patch
from urllib.request import Request

import supabase_course_access as access


class FakeResponse:
    def __init__(self, body=b""):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class SupabaseCourseAccessTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SUPABASE_URL": "https://project.example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test-only",
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)
        self.identity = {
            "provider": "Google",
            "user_id": "subject-1",
            "display_name": "Learner",
        }

    def test_role_lookup_is_scoped_to_provider_subject_and_course(self):
        with patch.object(access, "urlopen", return_value=FakeResponse(b'[{"role":"instructor"}]')) as send:
            role = access.get_course_role(self.identity, "course-1")

        self.assertEqual(role, "instructor")
        request = send.call_args.args[0]
        self.assertIsInstance(request, Request)
        self.assertIn("course_id=eq.course-1", request.full_url)
        self.assertIn("auth_provider=eq.google", request.full_url)
        self.assertIn("provider_user_id=eq.subject-1", request.full_url)

    def test_missing_role_returns_none(self):
        with patch.object(access, "urlopen", return_value=FakeResponse(b"[]")):
            self.assertIsNone(access.get_course_role(self.identity, "course-1"))

    def test_request_sends_server_derived_identity_and_bounded_reason(self):
        response = {"request_id": "request-1", "status": "pending"}
        with patch.object(access, "urlopen", return_value=FakeResponse(json.dumps(response).encode())) as send:
            result = access.request_course_instructor_access(self.identity, "course-1", "  Please let me author.  ")

        self.assertEqual(result, response)
        request = send.call_args.args[0]
        self.assertIn("/rpc/request_course_instructor_access", request.full_url)
        self.assertEqual(json.loads(request.data), {
            "p_course_id": "course-1",
            "p_auth_provider": "google",
            "p_provider_user_id": "subject-1",
            "p_display_name": "Learner",
            "p_reason": "Please let me author.",
        })

    def test_request_rejects_long_reason_before_network_access(self):
        with patch.object(access, "urlopen") as send:
            with self.assertRaises(access.CourseAccessStoreError):
                access.request_course_instructor_access(self.identity, "course-1", "x" * 1001)
        send.assert_not_called()

    def test_review_only_accepts_approved_or_rejected_decisions(self):
        with patch.object(access, "urlopen") as send:
            with self.assertRaises(access.CourseAccessStoreError):
                access.review_course_access_request("request-1", "course-1", self.identity, "admin")
        send.assert_not_called()

    def test_review_uses_authenticated_reviewer_identity(self):
        response = {"reviewed": True, "status": "approved"}
        with patch.object(access, "urlopen", return_value=FakeResponse(json.dumps(response).encode())) as send:
            result = access.review_course_access_request(
                "request-1", "course-1", self.identity, "approved"
            )

        self.assertEqual(result, response)
        request = send.call_args.args[0]
        self.assertIn("/rpc/review_course_access_request", request.full_url)
        self.assertEqual(json.loads(request.data), {
            "p_request_id": "request-1",
            "p_course_id": "course-1",
            "p_reviewer_provider": "google",
            "p_reviewer_user_id": "subject-1",
            "p_decision": "approved",
        })

    def test_personal_generation_reservation_uses_server_daily_cap(self):
        response = {"reserved": True, "daily_limit": 3, "used_today": 1}
        with patch.object(access, "urlopen", return_value=FakeResponse(json.dumps(response).encode())) as send:
            result = access.reserve_personal_challenge_generation(
                "operation-1", self.identity, "course-1", 3
            )

        self.assertEqual(result, response)
        request = send.call_args.args[0]
        self.assertIn("/rpc/reserve_personal_challenge_generation", request.full_url)
        self.assertEqual(json.loads(request.data)["p_daily_limit"], 3)

    def test_personal_generation_limit_is_bounded(self):
        with patch.object(access, "urlopen") as send:
            with self.assertRaises(access.CourseAccessStoreError):
                access.reserve_personal_challenge_generation(
                    "operation-1", self.identity, "course-1", 11
                )
        send.assert_not_called()


if __name__ == "__main__":
    unittest.main()
