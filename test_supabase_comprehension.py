import json
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import supabase_comprehension as store
from test_supabase_challenge_rounds import FakeResponse


def test_comprehension_storage_scopes_owner_course_and_round():
    round_id = str(uuid4())
    identity = {"provider": "google", "user_id": "student-1"}
    responses = [
        FakeResponse(json.dumps([{"round_id": round_id, "comprehension_answer": None, "comprehension_grade": None}]).encode()),
        FakeResponse(json.dumps([{"comprehension_question": "Why?", "comprehension_model_answer": "Secret"}]).encode()),
        FakeResponse(b'[{"submission_id":"20261202_120000_123456"}]'),
        FakeResponse(b'[{"submission_id":"20261202_120000_123456"}]'),
    ]
    with patch.object(store, "_configuration", return_value=("https://example.test", "secret")), patch.object(store, "urlopen", side_effect=responses) as send:
        result = store.get_submission_comprehension("20261202_120000_123456", identity, "course-1")
        assert store.save_comprehension_answer("20261202_120000_123456", identity, "course-1", 'answer, "yes"\\no & +')
        assert store.save_comprehension_grade("20261202_120000_123456", identity, "course-1", 'answer, "yes"\\no & +', 2)
    assert result["status"] == "pending"
    submission_query = parse_qs(urlsplit(send.call_args_list[0].args[0].full_url).query)
    assert submission_query["auth_provider"] == ["eq.google"]
    assert submission_query["provider_user_id"] == ["eq.student-1"]
    assert submission_query["course_id"] == ["eq.course-1"]
    round_query = parse_qs(urlsplit(send.call_args_list[1].args[0].full_url).query)
    assert round_query["round_id"] == [f"eq.{round_id}"]
    assert round_query["course_id"] == ["eq.course-1"]
    update = send.call_args_list[2].args[0]
    assert parse_qs(urlsplit(update.full_url).query)["comprehension_grade"] == ["is.null"]
    assert json.loads(update.data) == {"comprehension_answer": 'answer, "yes"\\no & +'}
    update = send.call_args_list[3].args[0]
    update_query = parse_qs(urlsplit(update.full_url).query)
    assert update_query["comprehension_grade"] == ["is.null"]
    assert update_query["comprehension_answer"] == ['eq.answer, "yes"\\no & +']
    assert update_query["auth_provider"] == ["eq.google"]
    assert update_query["provider_user_id"] == ["eq.student-1"]
    assert update_query["course_id"] == ["eq.course-1"]
    assert json.loads(update.data)["comprehension_grade"] == 2
    assert "comprehension_answer" not in json.loads(update.data)


def test_conditional_writes_report_no_matching_row():
    identity = {"provider": "google", "user_id": "student-1"}
    with patch.object(store, "_request", return_value=[]):
        assert not store.save_comprehension_answer("20261202_120000_123456", identity, "course-1", "answer")
        assert not store.save_comprehension_grade("20261202_120000_123456", identity, "course-1", "answer", 2)


def test_missing_owner_and_legacy_round_never_return_model_answer():
    identity = {"provider": "google", "user_id": "student-2"}
    with patch.object(store, "_request", return_value=[]) as request:
        assert store.get_submission_comprehension("20261202_120000_123456", identity, "course-1") is None
        assert request.call_count == 1
    with patch.object(store, "_request", side_effect=[
        [{"round_id": str(uuid4())}], [{"comprehension_question": None, "comprehension_model_answer": None}],
    ]):
        assert store.get_submission_comprehension("20261202_120000_123456", identity, "course-1") == {"status": "legacy"}