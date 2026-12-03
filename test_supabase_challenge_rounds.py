import json
import os
import unittest
from unittest.mock import patch
from urllib.request import Request
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import supabase_challenge_rounds as rounds


class FakeResponse:
    def __init__(self, body=b""):
        self.body = body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return None

    def read(self):
        return self.body


class SupabaseChallengeRoundTests(unittest.TestCase):
    def setUp(self):
        self.env = patch.dict(os.environ, {
            "SUPABASE_URL": "https://project.example.supabase.co",
            "SUPABASE_SECRET_KEY": "sb_secret_test-only",
        }, clear=False)
        self.env.start()
        self.addCleanup(self.env.stop)

    def test_publish_uploads_private_bundle_and_metadata(self):
        round_id = str(uuid4())
        manifest = {
            "round_id": round_id,
            "github_url": "https://github.com/acme/demo",
            "target_file": "src/main.py",
            "artifact_hash": "a" * 64,
            "tests_hash": "b" * 64,
            "timer_minutes": 30,
            "quota_units_per_student": 35,
            "chat_messages_per_student": 4,
            "hints_per_student": 0,
            "visibility": "private",
        }
        with patch.object(rounds, "urlopen", side_effect=[FakeResponse(), FakeResponse()]) as open_url:
            rounds.save_challenge_round(
                manifest, b"zip-bundle", "huggingface:teacher-1",
                comprehension_question="Why?", comprehension_model_answer="Private answer",
            )

        self.assertEqual(open_url.call_count, 2)
        upload_request = open_url.call_args_list[0].args[0]
        metadata_request = open_url.call_args_list[1].args[0]
        self.assertIsInstance(upload_request, Request)
        self.assertIn(f"{round_id}.zip", upload_request.full_url)
        self.assertEqual(upload_request.data, b"zip-bundle")
        row = json.loads(metadata_request.data)
        self.assertEqual(row["round_id"], round_id)
        self.assertEqual(row["artifact_hash"], "a" * 64)
        self.assertEqual(row["storage_path"], f"rounds/{round_id}.zip")
        self.assertEqual(row["status"], "prepared")
        self.assertEqual(row["published_by"], "huggingface:teacher-1")
        self.assertEqual(row["course_id"], "local")
        self.assertEqual(row["quota_units_per_student"], 35)
        self.assertEqual(row["chat_messages_per_student"], 4)
        self.assertEqual(row["hints_per_student"], 0)
        self.assertEqual(row["visibility"], "private")
        self.assertEqual(row["comprehension_question"], "Why?")
        self.assertEqual(row["comprehension_model_answer"], "Private answer")
        self.assertNotIn("Private answer", json.dumps(manifest))
        self.assertNotIn(b"Private answer", upload_request.data)
        self.assertNotIn("secret_tests", row)

    def test_publish_rejects_invalid_internal_budget_before_network_access(self):
        manifest = {
            "round_id": str(uuid4()),
            "github_url": "https://github.com/acme/demo",
            "target_file": "main.py",
            "artifact_hash": "a" * 64,
            "tests_hash": "b" * 64,
            "quota_units_per_student": 103,
        }
        with patch.object(rounds, "urlopen") as send:
            with self.assertRaises(rounds.ChallengeRoundStoreError):
                rounds.save_challenge_round(manifest, b"zip-bundle")
        send.assert_not_called()

    def test_legacy_public_round_is_not_loaded_or_downloaded(self):
        round_id = str(uuid4())
        with patch.object(rounds, "urlopen", return_value=FakeResponse(json.dumps([
            {"round_id": round_id, "visibility": "public"},
        ]).encode())) as send:
            self.assertIsNone(rounds.load_challenge_round(round_id))
        self.assertEqual(send.call_count, 1)
        self.assertEqual(parse_qs(urlsplit(send.call_args.args[0].full_url).query)["visibility"], ["eq.private"])

    def test_round_transitions_and_admission_use_server_only_rpcs(self):
        round_id = str(uuid4())
        responses = [
            FakeResponse(b'{"updated":true,"status":"open"}'),
            FakeResponse(b'{"updated":true,"status":"closed"}'),
            FakeResponse(b'{"admitted":false,"reason":"round_not_open","status":"closed"}'),
        ]
        with patch.object(rounds, "urlopen", side_effect=responses) as send:
            opened = rounds.transition_challenge_round(round_id, "huggingface:teacher-1", "open", "course-1")
            closed = rounds.transition_challenge_round(round_id, "huggingface:teacher-1", "close", "course-1")
            admission = rounds.admit_challenge_round(round_id, "course-1", "google", "student-1")

        self.assertEqual(opened["status"], "open")
        self.assertEqual(closed["status"], "closed")
        self.assertFalse(admission["admitted"])
        self.assertIn("/rpc/transition_challenge_round", send.call_args_list[1].args[0].full_url)
        self.assertIn("/rpc/admit_challenge_round", send.call_args_list[2].args[0].full_url)
        self.assertEqual(json.loads(send.call_args_list[0].args[0].data)["p_actor"], "huggingface:teacher-1")
        self.assertEqual(json.loads(send.call_args_list[0].args[0].data)["p_course_id"], "course-1")
        admission_payload = json.loads(send.call_args_list[2].args[0].data)
        self.assertEqual(admission_payload["p_course_id"], "course-1")
        self.assertEqual(admission_payload["p_auth_provider"], "google")
        self.assertEqual(admission_payload["p_provider_user_id"], "student-1")

    def test_round_settings_update_is_scoped_to_creator_course_and_prepared_state(self):
        round_id = str(uuid4())
        row = {
            "round_id": round_id,
            "timer_minutes": 0,
            "chat_messages_per_student": 7,
            "hints_per_student": 2,
            "status": "prepared",
        }
        with patch.object(rounds, "urlopen", return_value=FakeResponse(json.dumps([row]).encode())) as send:
            updated = rounds.update_challenge_round_settings(
                round_id,
                "course-2",
                "huggingface:teacher-2",
                time_limit_enabled=False,
                timer_minutes=30,
                chat_messages_per_student=7,
                hints_per_student=2,
            )

        request = send.call_args.args[0]
        query = parse_qs(urlsplit(request.full_url).query)
        payload = json.loads(request.data)
        self.assertEqual(request.method, "PATCH")
        self.assertEqual(query["published_by"], ["eq.huggingface:teacher-2"])
        self.assertEqual(query["status"], ["eq.prepared"])
        self.assertEqual(payload["timer_minutes"], 0)
        self.assertEqual(payload["quota_units_per_student"], 9)
        self.assertEqual(payload["hints_per_student"], 2)
        self.assertNotIn("quota_units_per_student", updated)
        self.assertEqual(updated["chat_messages_per_student"], 7)

    def test_public_publish_is_rejected_before_upload(self):
        round_id = str(uuid4())
        manifest = {
            "round_id": round_id,
            "github_url": "https://github.com/acme/demo",
            "target_file": "src/main.py",
            "artifact_hash": "a" * 64,
            "tests_hash": "b" * 64,
            "timer_minutes": 30,
            "quota_units_per_student": 35,
            "chat_messages_per_student": 4,
            "visibility": "public",
        }
        with patch.object(rounds, "urlopen") as open_url:
            with self.assertRaises(rounds.ChallengeRoundStoreError):
                rounds.save_challenge_round(manifest, b"zip-bundle", "huggingface:creator")
        open_url.assert_not_called()

    def test_hint_only_settings_preserve_shared_quota(self):
        with patch.object(rounds, "urlopen", return_value=FakeResponse(b'[{"hints_per_student":0}]')) as send:
            rounds.update_challenge_round_settings(
                str(uuid4()), "local", "google:teacher", time_limit_enabled=False,
                timer_minutes=0, hints_per_student=0,
            )
        payload = json.loads(send.call_args.args[0].data)
        self.assertEqual(payload["hints_per_student"], 0)
        self.assertNotIn("quota_units_per_student", payload)
        self.assertNotIn("chat_messages_per_student", payload)

    def test_invalid_hint_limits_are_rejected_before_network(self):
        for value in (-1, 6, True, 1.5, "1"):
            with self.subTest(value=value), patch.object(rounds, "urlopen") as send:
                with self.assertRaises(rounds.ChallengeRoundStoreError):
                    rounds.update_challenge_round_settings(
                        str(uuid4()), "local", "google:teacher", time_limit_enabled=False,
                        timer_minutes=0, hints_per_student=value,
                    )
                send.assert_not_called()

    def test_hint_claim_and_state_are_identity_scoped_rpcs(self):
        round_id = str(uuid4())
        identity = {"provider": "google", "user_id": "student"}
        with patch.object(rounds, "urlopen", return_value=FakeResponse(b'{"found":true}')) as send:
            rounds.get_round_hint_state(round_id, identity)
            rounds.claim_round_hint(round_id, identity)
        self.assertIn("/rpc/get_round_hint_state", send.call_args_list[0].args[0].full_url)
        request = send.call_args_list[1].args[0]
        self.assertIn("/rpc/claim_round_hint", request.full_url)
        self.assertEqual(json.loads(request.data), {
            "p_round_id": round_id, "p_auth_provider": "google", "p_provider_user_id": "student",
        })

    def test_round_transition_preserves_non_publisher_denial(self):
        round_id = str(uuid4())
        with patch.object(rounds, "urlopen", return_value=FakeResponse(
            b'{"updated":false,"reason":"not_publisher"}'
        )):
            result = rounds.transition_challenge_round(round_id, "google:other-teacher", "open", "course-1")

        self.assertEqual(result, {"updated": False, "reason": "not_publisher"})

    def test_round_publisher_lookup_is_scoped_to_round_and_course(self):
        round_id = str(uuid4())
        with patch.object(rounds, "urlopen", return_value=FakeResponse(
            json.dumps([{"published_by": "huggingface:creator-1"}]).encode("utf-8")
        )) as send:
            publisher = rounds.get_challenge_round_publisher(round_id, "course-7")

        request = send.call_args.args[0]
        self.assertEqual(publisher, "huggingface:creator-1")
        self.assertIn("select=published_by", request.full_url)
        self.assertIn(f"round_id=eq.{round_id}", request.full_url)
        self.assertIn("course_id=eq.course-7", request.full_url)

    def test_load_fetches_metadata_then_private_bundle(self):
        round_id = str(uuid4())
        row = [{
            "round_id": round_id,
            "repo_url": "https://github.com/acme/demo",
            "target_file": "src/main.py",
            "artifact_hash": "a" * 64,
            "tests_hash": "b" * 64,
            "timer_minutes": 15,
            "chat_messages_per_student": 6,
            "hints_per_student": 3,
            "storage_path": f"rounds/{round_id}.zip",
        }]
        with patch.object(rounds, "urlopen", side_effect=[
            FakeResponse(json.dumps(row).encode("utf-8")),
            FakeResponse(b"zip-bundle"),
        ]) as open_url:
            loaded = rounds.load_challenge_round(round_id)

        manifest, archive = loaded
        self.assertEqual(archive, b"zip-bundle")
        self.assertEqual(manifest["round_id"], round_id)
        self.assertEqual(manifest["github_url"], row[0]["repo_url"])
        self.assertEqual(manifest["chat_messages_per_student"], 6)
        self.assertEqual(manifest["hints_per_student"], 3)
        self.assertEqual(open_url.call_count, 2)

    def test_missing_database_row_returns_none(self):
        with patch.object(rounds, "urlopen", return_value=FakeResponse(b"[]")):
            self.assertIsNone(rounds.load_challenge_round(str(uuid4())))

    def test_invalid_round_id_is_rejected_before_network_access(self):
        with patch.object(rounds, "urlopen") as open_url:
            with self.assertRaises(rounds.ChallengeRoundStoreError):
                rounds.load_challenge_round("not-a-uuid")
        open_url.assert_not_called()


if __name__ == "__main__":
    unittest.main()