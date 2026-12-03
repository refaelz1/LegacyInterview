from types import SimpleNamespace
from unittest.mock import patch

import pytest

from llm_config import redact_student_text
from orchestrator import hint_graph, scoring


@pytest.mark.parametrize(
    ("text", "secret", "replacement"),
    [
        ("My name is Alice Smith, please help", "Alice Smith", "[REDACTED NAME]"),
        ("שמי ישראל ישראלי, עזרה בבקשה", "ישראל ישראלי", "[REDACTED NAME]"),
        ("קוראים לי ישראל ישראלי", "ישראל ישראלי", "[REDACTED NAME]"),
        ("שמי הוא ישראל ישראלי", "ישראל ישראלי", "[REDACTED NAME]"),
        ("name = 'Alice Smith'", "Alice Smith", "[REDACTED NAME]"),
        ("Email alice@example.com", "alice@example.com", "[REDACTED EMAIL]"),
        ("Call 050-123-4567", "050-123-4567", "[REDACTED PHONE]"),
        ("Call +972 50 123 4567", "+972 50 123 4567", "[REDACTED PHONE]"),
        ("Call +1 (212) 555-0123", "+1 (212) 555-0123", "[REDACTED PHONE]"),
        ("תעודת זהות: 123456782", "123456782", "[REDACTED ID]"),
        ('ת"ז: 123456789', "123456789", "[REDACTED ID]"),
        ("id: 123456789", "123456789", "[REDACTED ID]"),
        ("number 123456782", "123456782", "[REDACTED ID]"),
    ],
)
def test_redacts_identifiers(text, secret, replacement):
    result = redact_student_text(text)
    assert secret not in result
    assert replacement in result


def test_preserves_unrelated_code_and_numbers():
    code = "def calculate_total(items):\n    return sum(items) + 123456789\n"
    assert redact_student_text(code) == code


def test_chat_redacts_history_and_all_context_before_model_call():
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content="OK\nGAVE_HINT:NO"))
    captured = []
    state = {
        "messages": [
            {"role": "user", "content": "My name is Alice Smith"},
            {"role": "assistant", "content": "Contact alice@example.com"},
            {"role": "user", "content": "Explain this, call 050-123-4567"},
        ],
        "hints_used": 0,
        "submission_attempts": 0,
        "allow_level": 0,
        "challenge_info": {
            "function_name": "id: 123456789",
            "student_visible_code": "# שמי ישראל ישראלי\nreturn 42",
            "public_test_source": "# email alice@example.com",
            "bug_func_names": ["calculate"],
            "bug_func_sources_list": ["# phone 050-123-4567"],
        },
    }
    with patch.object(hint_graph, "get_llm", return_value=model):
        result = hint_graph.node_generate_hint(state)
    outbound = "\n".join(message.content for message in captured)
    for secret in ("Alice Smith", "alice@example.com", "050-123-4567", "123456789", "ישראל ישראלי"):
        assert secret not in outbound
    assert "return 42" in outbound
    assert result["response"] == "OK"
    assert state["messages"][0]["content"] == "My name is Alice Smith"


def test_submission_review_redacts_code_diff_and_test_output():
    captured = []
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content='{"score": 90, "explanation": "Good."}'))
    with patch.object(scoring, "get_llm", return_value=model):
        result = scoring.llm_score_submission(
            [{"name": "calculate", "buggy": "return 0", "student": "# שמי ישראל ישראלי\nreturn 42", "expected": "return 42"}],
            0, 1, 1, 1, "contact alice@example.com",
            submission_diff="+ # My name is Alice Smith\n+ # 050-123-4567\n+ # ID: 123456789",
        )
    outbound = "\n".join(message.content for message in captured)
    for secret in ("ישראל ישראלי", "alice@example.com", "Alice Smith", "050-123-4567", "123456789"):
        assert secret not in outbound
    assert "return 42" in outbound
    assert result == {"score": 90, "explanation": "Good."}


def test_get_hint_redacts_structured_history_for_explanations():
    captured = []
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content="OK\nGAVE_HINT:NO"))
    history = [{"role": "user", "content": [{"type": "text", "text": "Email alice@example.com"}]}]
    with patch.object(hint_graph, "get_llm", return_value=model):
        result = hint_graph.get_hint("Explain this code, my name is Alice Smith", history, 0, 0, {})
    assert captured[1].content == [{"type": "text", "text": "Email [REDACTED EMAIL]"}]
    assert "Alice Smith" not in captured[-1].content
    assert history[0]["content"][0]["text"] == "Email alice@example.com"
    assert result["response"] == "OK"


def test_saved_submission_review_redacts_outbound_snapshot():
    captured = []
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content='{"score": 90, "explanation": "Good."}'))
    record = {
        "challenge": {"buggy_code": "def solve():\n    return 0\n", "original_code": "def solve():\n    return 1\n", "bug_func_names": ["solve"]},
        "submission": {"student_code": "def solve():\n    # My name is Alice Smith\n    return 1\n", "student_diff": "+ # alice@example.com"},
        "tests": {"before_passed": 0, "before_total": 1, "passed_tests": 1, "total_tests": 1, "test_output": "050-123-4567"},
    }
    with patch.object(scoring, "get_llm", return_value=model):
        result = scoring.review_submission_record(record)
    outbound = "\n".join(message.content for message in captured)
    assert "Alice Smith" not in outbound
    assert "alice@example.com" not in outbound
    assert "050-123-4567" not in outbound
    assert "return 1" in outbound
    assert result["score"] == 90


def test_review_redacts_before_truncating_patch_and_test_output():
    captured = []
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content='{"score": 90}'))
    with patch.object(scoring, "get_llm", return_value=model):
        scoring.llm_score_submission(
            [], 0, 1, 1, 1, "x" * 1994 + " alice@example.com",
            submission_diff="x" * 7994 + " alice@example.com",
        )
    outbound = captured[1].content
    assert "alice@" not in outbound


def test_evaluate_submission_redacts_live_review():
    captured = []
    model = SimpleNamespace(invoke=lambda messages: captured.extend(messages) or SimpleNamespace(content='{"score": 90}'))
    test_result = {"passed": 1, "total": 1, "output": "alice@example.com", "per_test": []}
    with patch.object(scoring, "get_llm", return_value=model), patch.object(
        scoring, "run_tests", return_value=test_result
    ), patch.object(scoring, "run_secret_tests", return_value=test_result):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code="def solve():\n    # My name is Alice Smith\n    return 2\n",
            original_code="def solve():\n    return 1\n",
            bug_func_name="solve",
            hints_used=0,
        )
    outbound = "\n".join(message.content for message in captured)
    assert "Alice Smith" not in outbound
    assert "alice@example.com" not in outbound
    assert result["llm_score"] == 90