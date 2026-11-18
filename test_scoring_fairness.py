from unittest.mock import patch

from orchestrator import scoring


def _test_result(passed: int, total: int) -> dict:
    return {
        "passed": passed,
        "total": total,
        "output": "tests completed",
        "all_passed": passed == total,
        "per_test": [
            {"num": index + 1, "status": "PASS" if index < passed else "FAIL"}
            for index in range(total)
        ],
    }


def test_all_passing_bug_fix_gets_full_test_grade_independent_of_llm():
    original = "def result():\n    return 1\n"
    student = "def result():\n    return 2\n"
    with patch.object(scoring, "run_tests", return_value=_test_result(1, 1)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 1)
    ), patch.object(scoring, "llm_score_submission", return_value={
        "score": 80,
        "explanation": "Tests pass; the style differs from the reference.",
    }):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code=original,
            bug_func_name="result",
            hints_used=0,
            bug_func_names=["result"],
        )

    assert result["all_passed"] is True
    assert result["test_score"] == 100
    assert result["llm_score"] == 80
    assert result["total_score"] == 100


def test_partial_test_grade_is_deterministic_and_llm_is_advisory():
    original = "def result():\n    return 1\n"
    student = "def result():\n    return 2\n"
    with patch.object(scoring, "run_tests", return_value=_test_result(1, 2)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 1)
    ), patch.object(scoring, "llm_score_submission", return_value={
        "score": 25,
        "explanation": "One test fails.",
    }):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code=original,
            bug_func_name="result",
            hints_used=0,
            bug_func_names=["result"],
        )

    assert result["all_passed"] is False
    assert result["test_score"] == 67
    assert result["llm_score"] == 25
    assert result["total_score"] == 67


def test_unrelated_function_change_gets_small_capped_deterministic_penalty():
    buggy = (
        "def result():\n    return 0\n\n"
        "def helper():\n    return 1\n"
    )
    student = (
        "def result():\n    return 1\n\n"
        "def helper():\n    return 2\n\n"
        "def debug_dump():\n    return True\n"
    )
    with patch.object(scoring, "run_tests", return_value=_test_result(1, 1)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 1)
    ), patch.object(scoring, "llm_score_submission", return_value={"score": 100, "explanation": "Tests pass."}):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code=buggy.replace("return 0", "return 1", 1),
            sabotaged_code=buggy,
            bug_func_name="result",
            bug_func_names=["result"],
            hints_used=0,
        )

    assert result["test_score"] == 100
    assert result["scope_penalty"] == 4
    assert result["unrelated_functions"] == ["debug_dump", "helper"]
    assert result["total_score"] == 96


def test_helper_called_by_bug_function_is_not_penalized_as_unrelated():
    buggy = "def result():\n    return 0\n"
    student = "def result():\n    return helper()\n\ndef helper():\n    return 1\n"
    with patch.object(scoring, "run_tests", return_value=_test_result(1, 1)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 1)
    ), patch.object(scoring, "llm_score_submission", return_value={"score": 100, "explanation": "Tests pass."}):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code="def result():\n    return 1\n",
            sabotaged_code=buggy,
            bug_func_name="result",
            bug_func_names=["result"],
            hints_used=0,
        )

    assert result["scope_penalty"] == 0
    assert result["unrelated_functions"] == []
    assert result["total_score"] == 100