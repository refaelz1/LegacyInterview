import json
import os
import unittest
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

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

    def test_feedback_checks_student_owner_and_instructor_round_publisher(self):
        submission_id, round_id = "20261202_120000_123456", str(uuid4())
        teacher = {"provider": "huggingface", "user_id": "teacher"}
        with patch.object(history, "_get_rows", side_effect=[
            [{"round_id": round_id}], [{"feedback": "Good work", "updated_at": "today"}],
        ]) as get_rows:
            result = history.get_feedback(submission_id, self.identity, "course-7")
        self.assertEqual(result["feedback"], "Good work")
        query = get_rows.call_args_list[0].args[3]
        self.assertEqual(query["provider_user_id"], "eq.student-1")
        self.assertEqual(query["auth_provider"], "eq.huggingface")
        self.assertEqual(query["course_id"], "eq.course-7")
        with patch.object(history, "_get_rows", side_effect=[
            [{"round_id": round_id}], [{"published_by": "huggingface:other"}],
        ]) as get_rows:
            self.assertIsNone(history.get_feedback(submission_id, teacher, "course-7", instructor=True))
            self.assertEqual(get_rows.call_count, 2)
        with patch.object(history, "_get_rows", side_effect=[
            [{"round_id": round_id}], [{"published_by": "huggingface:other"}], [],
        ]):
            self.assertEqual(history.get_feedback(submission_id, teacher, "course-7", instructor=True, is_admin=True)["feedback"], None)

    def test_round_export_paginates_and_queries_only_authorized_course(self):
        round_id = str(uuid4())
        teacher = {"provider": "huggingface", "user_id": "teacher"}
        attempts = [{"workspace_id": str(index)} for index in range(1000)]
        with patch.object(history, "_get_rows", side_effect=[
            [{"published_by": "huggingface:teacher"}], attempts, [{"workspace_id": "last"}], [], [],
        ]) as get_rows:
            result = history.get_round_export(teacher, round_id, "course-7")
        self.assertEqual(len(result["attempts"]), 1001)
        self.assertEqual(get_rows.call_args_list[2].args[3]["offset"], "1000")
        for call in get_rows.call_args_list[:4]:
            self.assertEqual(call.args[3]["course_id"], "eq.course-7")
            self.assertEqual(call.args[3]["round_id"], f"eq.{round_id}")
        attempt_select = get_rows.call_args_list[1].args[3]["select"]
        for field in ("attempt_chat_history:payload->chat_log", "attempt_hint_history:payload->hint_log", "public_test_runs:payload->public_test_runs", "last_public_test_result:payload->last_public_test_result"):
            self.assertIn(field, attempt_select)
        query = get_rows.call_args_list[4].args[3]["select"]
        for field in ("submission_chat_history:payload->submission->chat_history", "submission_hint_history:payload->submission->hint_history", "self_assessment:payload->submission->self_assessment", "confidence:payload->submission->self_assessment->>confidence", "known_limitations:payload->submission->self_assessment->>known_limitations"):
            self.assertIn(field, query)
        self.assertIn("comprehension_grade", query)
        self.assertIn("is_late", query)
        self.assertNotIn("model_answer", query)
        self.assertNotIn("secret_tests", query)
        with patch.object(history, "_get_rows", return_value=[{"published_by": "huggingface:other"}]) as get_rows:
            self.assertIsNone(history.get_round_export(teacher, round_id, "course-7"))
            self.assertEqual(get_rows.call_count, 1)
        with patch.object(history, "_get_rows", side_effect=[[{"published_by": "huggingface:other"}], [], []]):
            self.assertEqual(history.get_round_export(teacher, round_id, "course-7", is_admin=True), {"attempts": [], "submissions": [], "feedback": []})
        with patch.object(history, "_get_rows") as get_rows:
            self.assertIsNone(history.get_round_export({}, round_id, "course-7", is_admin=True))
            get_rows.assert_not_called()

    def test_public_round_attempts_are_unavailable(self):
        round_id = str(uuid4())
        teacher = {"provider": "huggingface", "user_id": "teacher"}
        with patch.object(history, "_get_rows", side_effect=[
            [{"round_id": round_id, "published_by": "huggingface:teacher", "visibility": "public"}],
        ]) as get_rows:
            result = history.get_instructor_round_attempts(teacher, round_id, "course-7")
        self.assertIsNone(result)
        self.assertEqual(get_rows.call_count, 1)

    def test_round_export_preserves_selected_research_payloads(self):
        round_id = str(uuid4())
        teacher = {"provider": "huggingface", "user_id": "teacher"}
        submission_id = "20261202_120000_123456"
        chat = [{"question": 'Why, "here"?\nNext', "response": "Check the branch", "gave_hint": True}]
        attempt = {"workspace_id": "a", "attempt_chat_history": chat, "attempt_hint_history": chat,
                   "public_test_runs": [{"ran_at": "now", "passed": 1, "total": 2}],
                   "last_public_test_result": {"output": "public output", "per_test": [{"num": 1, "status": "PASS"}]}}
        submission = {"workspace_id": "a", "submission_id": submission_id, "submission_chat_history": chat,
                      "submission_hint_history": chat, "self_assessment": {"confidence": 4, "known_limitations": "edge case"}}
        with patch.object(history, "_get_rows", side_effect=[
            [{"published_by": "huggingface:teacher"}], [attempt], [], [submission], [], [],
        ]) as get_rows:
            result = history.get_round_export(teacher, round_id, "course-7")
        self.assertEqual(result["attempts"], [attempt])
        self.assertEqual(result["submissions"], [submission])
        self.assertEqual(get_rows.call_args_list[5].args[3]["submission_id"], f"in.({submission_id})")
        for call in get_rows.call_args_list[1:5]:
            self.assertEqual(call.args[3]["course_id"], "eq.course-7")
            self.assertEqual(call.args[3]["round_id"], f"eq.{round_id}")

    def test_feedback_upsert_is_durable_and_requires_authorized_submission(self):
        submission_id = "20261202_120000_123456"
        teacher = {"provider": "huggingface", "user_id": "teacher"}
        stored = {"feedback": "Useful feedback", "updated_at": "today"}
        with patch.object(history, "get_feedback", return_value={"feedback": None}), patch.object(
            history, "urlopen", return_value=FakeResponse(json.dumps([stored]).encode())
        ) as send:
            self.assertEqual(history.save_feedback(submission_id, teacher, "course-7", "Useful feedback"), stored)
        request = send.call_args.args[0]
        self.assertEqual(request.method, "POST")
        self.assertEqual(json.loads(request.data)["submission_id"], submission_id)
        self.assertIn("resolution=merge-duplicates", request.headers["Prefer"])
        with patch.object(history, "get_feedback", return_value=None), patch.object(history, "urlopen") as send:
            self.assertIsNone(history.save_feedback(submission_id, teacher, "course-7", "Denied"))
            send.assert_not_called()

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
            self.assertNotIn("payload", query["select"][0].split(","))
            self.assertNotIn("review_report", query["select"][0])
        select = parse_qs(urlsplit(send.call_args_list[1].args[0].full_url).query)["select"][0]
        self.assertIn("deadline:payload->submission->>deadline", select)
        self.assertIn("is_late:payload->submission->is_late", select)
        self.assertEqual({field for field in select.split(",") if "payload" in field}, {
            "deadline:payload->submission->>deadline", "is_late:payload->submission->is_late",
        })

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
                "comprehension_grade": 0,
                "submitted_at": "2026-01-01T11:00:00Z", "deadline": "2026-01-01T10:59:00Z", "is_late": True,
            }]).encode()),
        ]
        with patch.dict(os.environ, {"COURSE_ID": "course-7"}), patch.object(
            history, "urlopen", side_effect=responses
        ) as send:
            result = history.get_instructor_dashboard(
                {"provider": "huggingface", "user_id": "teacher-1"}
            )

        self.assertEqual(result["rounds"][0]["participants"][0]["latest_score"], 88)
        self.assertEqual(result["rounds"][0]["participants"][0]["comprehension_grade"], 0)
        self.assertTrue(result["rounds"][0]["participants"][0]["is_late"])
        self.assertEqual(result["rounds"][0]["participants"][0]["deadline"], "2026-01-01T10:59:00Z")
        round_query = parse_qs(urlsplit(send.call_args_list[0].args[0].full_url).query)
        self.assertEqual(round_query["course_id"], ["eq.course-7"])
        self.assertEqual(round_query["published_by"], ["eq.huggingface:teacher-1"])
        for call in send.call_args_list[1:]:
            query = parse_qs(urlsplit(call.args[0].full_url).query)
            self.assertEqual(query["course_id"], ["eq.course-7"])
            self.assertNotIn("payload", query["select"][0].split(","))
        select = parse_qs(urlsplit(send.call_args_list[2].args[0].full_url).query)["select"][0]
        self.assertEqual({field for field in select.split(",") if "payload" in field}, {
            "deadline:payload->submission->>deadline", "is_late:payload->submission->is_late",
        })

    def test_private_round_attempts_returns_only_authorized_selected_fields(self):
        round_id, workspace_id, next_workspace_id = (str(uuid4()) for _ in range(3))
        teacher = {"provider": "huggingface", "user_id": "teacher-1"}
        responses = [
            [{"round_id": round_id, "published_by": "huggingface:teacher-1", "visibility": "private"}],
            [
                {"workspace_id": workspace_id, "student_name": "Learner", "status": "submitted",
                 "started_at": "2026-01-01T10:00:00Z", "updated_at": "2026-01-01T11:00:00Z", "hints_used": 1,
                 "chat_log": [{"question": "Why?", "response": "Check the branch", "gave_hint": True, "secret": "hidden"}],
                 "public_test_runs": [{"ran_at": "2026-01-01T10:10:00Z", "passed": 1, "total": 2, "secret": "hidden"}],
                 "public_test_history_complete": True, "payload": {"secret_tests": "hidden"}},
                {"workspace_id": next_workspace_id},
            ],
            [{"workspace_id": workspace_id, "submitted_at": "2026-01-01T11:00:00Z", "total_score": 88,
                            "comprehension_grade": 2, "comprehension_answer": "The branch was wrong",
                            "deadline": "2026-01-01T10:59:00Z", "is_late": True,
              "passed_tests": 4, "total_tests": 5, "public_passed": "2", "public_total": "2",
              "secret_passed": "2", "secret_total": "3", "student_diff": "+fix",
              "self_assessment": {"confidence": 4, "known_limitations": "edge case", "secret": "hidden"},
              "payload": {"secret_tests": "hidden"}}],
                        [],
        ]
        with patch.object(history, "_get_rows", side_effect=responses) as get_rows:
            result = history.get_instructor_round_attempts(teacher, round_id, "course-7", limit=1)

        self.assertTrue(result["has_more"])
        self.assertEqual(result["next_offset"], 1)
        attempt = result["attempts"][0]
        self.assertEqual(attempt["workspace_id"], workspace_id)
        self.assertEqual(attempt["chat_log"][0]["question"], "Why?")
        self.assertTrue(attempt["chat_log"][0]["gave_hint"])
        self.assertEqual(attempt["public_test_runs"][0]["passed"], 1)
        self.assertEqual(attempt["submissions"][0]["secret_total"], 3)
        self.assertEqual(attempt["submissions"][0]["comprehension_grade"], 2)
        self.assertEqual(attempt["submissions"][0]["comprehension_answer"], "The branch was wrong")
        self.assertTrue(attempt["submissions"][0]["is_late"])
        self.assertEqual(attempt["submissions"][0]["deadline"], "2026-01-01T10:59:00Z")
        self.assertNotIn("hidden", json.dumps(result))
        self.assertEqual(get_rows.call_args_list[0].args[3]["course_id"], "eq.course-7")
        self.assertEqual(get_rows.call_args_list[1].args[3]["round_id"], f"eq.{round_id}")
        self.assertEqual(get_rows.call_args_list[1].args[3]["limit"], "2")
        self.assertEqual(get_rows.call_args_list[2].args[3]["workspace_id"], f"in.({workspace_id})")
        self.assertIn("is_late:payload->submission->is_late", get_rows.call_args_list[2].args[3]["select"])

    def test_admin_dashboard_includes_other_private_rounds_but_only_owns_manage_controls(self):
        own_round, other_round = str(uuid4()), str(uuid4())
        identity = {"provider": "huggingface", "user_id": "teacher-1"}
        own = {"round_id": own_round, "published_by": "huggingface:teacher-1", "visibility": "private"}
        other = {"round_id": other_round, "published_by": "huggingface:teacher-2", "visibility": "private"}
        with patch.object(history, "_get_rows", side_effect=[[own], [own, other], [], []]) as get_rows:
            result = history.get_instructor_dashboard(identity, course_id="course-7", include_all_private=True)
        rounds = {row["round_id"]: row for row in result["rounds"]}
        self.assertEqual(len(rounds), 2)
        self.assertTrue(rounds[own_round]["can_manage"])
        self.assertFalse(rounds[other_round]["can_manage"])
        self.assertEqual(get_rows.call_args_list[1].args[3]["visibility"], "eq.private")
        self.assertEqual(get_rows.call_args_list[1].args[3]["course_id"], "eq.course-7")

    def test_private_round_attempts_denies_other_publisher_and_public_round_before_fetching_students(self):
        round_id = str(uuid4())
        teacher = {"provider": "huggingface", "user_id": "teacher-1"}
        for row in (
            {"round_id": round_id, "published_by": "huggingface:other", "visibility": "private"},
            {"round_id": round_id, "published_by": "huggingface:teacher-1", "visibility": "public"},
        ):
            with self.subTest(row=row), patch.object(history, "_get_rows", return_value=[row]) as get_rows:
                self.assertIsNone(history.get_instructor_round_attempts(teacher, round_id, "course-7"))
                self.assertEqual(get_rows.call_count, 1)

    def test_course_admin_can_access_other_publishers_private_round_without_inventing_history(self):
        round_id, workspace_id = str(uuid4()), str(uuid4())
        responses = [
            [{"round_id": round_id, "published_by": "huggingface:other", "visibility": "private"}],
            [{"workspace_id": workspace_id, "status": "in_progress"}],
            [],
        ]
        with patch.object(history, "_get_rows", side_effect=responses):
            result = history.get_instructor_round_attempts(self.identity, round_id, "course-7", is_admin=True)
        self.assertIsNone(result["attempts"][0]["public_test_runs"])
        self.assertFalse(result["attempts"][0]["public_test_history_complete"])
        self.assertIsNone(result["attempts"][0]["chat_log"])


if __name__ == "__main__":
    unittest.main()