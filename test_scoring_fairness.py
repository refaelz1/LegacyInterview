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