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


def test_llm_grade_contributes_ten_percent_when_all_tests_pass():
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
    assert result["total_score"] == 98


def test_llm_grade_contributes_ten_percent_when_some_tests_fail():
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
    assert result["total_score"] == 63


def test_three_public_and_three_secret_tests_have_equal_per_test_weight():
    with patch.object(scoring, "run_tests", return_value=_test_result(2, 3)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 3)
    ), patch.object(scoring, "llm_score_submission", return_value={
        "score": 0,
        "explanation": "The fix is incorrect.",
    }):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code="def result():\n    return 2\n",
            original_code="def result():\n    return 1\n",
            bug_func_name="result",
            hints_used=0,
            bug_func_names=["result"],
        )

    assert result["public_passed"] == 2
    assert result["public_total"] == 3
    assert result["secret_passed"] == 1
    assert result["secret_total"] == 3
    assert result["test_score"] == 50
    assert result["total_score"] == 45


def test_baseline_passing_guards_do_not_award_credit_for_unfixed_bug():
    before = [
        {"num": number, "status": "PASS" if number in {1, 2, 6, 7} else "FAIL"}
        for number in range(1, 11)
    ]
    buggy = "def result():\n    return 0\n"
    student = "def result():\n    value = 0\n    return value\n"

    def evaluate(public_passed):
        with patch.object(scoring, "run_tests", return_value=_test_result(public_passed, 5)), patch.object(
            scoring, "run_secret_tests", return_value=_test_result(2, 5)
        ), patch.object(scoring, "_run_tests_on_sabotaged", return_value={
            "passed": 4, "total": 10, "per_test": before,
        }), patch.object(scoring, "llm_score_submission", return_value={
            "score": 0, "explanation": "The bug remains.",
        }):
            return scoring.evaluate_submission(
                workspace_path="unused",
                student_code=student,
                original_code="def result():\n    return 1\n",
                sabotaged_code=buggy,
                target_file="main.py",
                bug_func_name="result",
                bug_func_names=["result"],
                hints_used=0,
            )

    no_detection_fixed = evaluate(2)
    one_detection_fixed = evaluate(3)

    assert no_detection_fixed["test_score"] == 0
    assert no_detection_fixed["total_score"] == 0
    assert one_detection_fixed["test_score"] == 17
    assert one_detection_fixed["total_score"] == 15


def test_ten_tests_award_credit_only_for_the_six_that_failed_on_baseline():
    buggy = "def result():\n    return 0\n"
    student = "def result():\n    value = 0\n    return value\n"
    baseline = {
        "passed": 4,
        "total": 10,
        "per_test": [
            {"num": number, "status": "PASS" if number in {1, 2, 6, 7} else "FAIL"}
            for number in range(1, 11)
        ],
    }

    with patch.object(scoring, "run_tests", return_value=_test_result(3, 5)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(2, 5)
    ), patch.object(scoring, "_run_tests_on_sabotaged", return_value=baseline), patch.object(
        scoring, "llm_score_submission", return_value={"score": 0, "explanation": "One failing test was fixed."}
    ):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code="def result():\n    return 1\n",
            sabotaged_code=buggy,
            target_file="main.py",
            bug_func_name="result",
            bug_func_names=["result"],
            hints_used=0,
        )

    assert result["passed"] == 5
    assert result["total_tests"] == 10
    assert result["test_score"] == 17
    assert result["total_score"] == 15


def test_llm_grade_can_contribute_at_most_ten_points():
    with patch.object(scoring, "run_tests", return_value=_test_result(0, 3)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(0, 3)
    ), patch.object(scoring, "llm_score_submission", return_value={
        "score": 100,
        "explanation": "The LLM assessment is perfect.",
    }):
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code="def result():\n    return 2\n",
            original_code="def result():\n    return 1\n",
            bug_func_name="result",
            hints_used=0,
            bug_func_names=["result"],
        )

    assert result["test_score"] == 0
    assert result["llm_score"] == 100
    assert result["total_score"] == 10


def test_full_patch_is_sent_to_llm_for_line_level_minimality_review():
    buggy = "def result():\n    return 0\n"
    student = "def result():\n    print('unrelated')\n    return 1\n"
    with patch.object(scoring, "run_tests", return_value=_test_result(1, 1)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(1, 1)
    ), patch.object(scoring, "llm_score_submission", return_value={
        "score": 72,
        "explanation": "The fix works, but the added print is unrelated.",
    }) as llm_review:
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=student,
            original_code="def result():\n    return 1\n",
            sabotaged_code=buggy,
            target_file="main.py",
            bug_func_name="result",
            bug_func_names=["result"],
            hints_used=0,
        )

    assert "print('unrelated')" in llm_review.call_args.kwargs["submission_diff"]
    assert result["scope_penalty"] == 0
    assert result["total_score"] == 97


def test_untouched_bug_function_gets_zero_without_llm_call():
    buggy = "def result():\n    return 0\n"
    with patch.object(scoring, "run_tests", return_value=_test_result(0, 1)), patch.object(
        scoring, "run_secret_tests", return_value=_test_result(0, 1)
    ), patch.object(scoring, "llm_score_submission") as llm_review:
        result = scoring.evaluate_submission(
            workspace_path="unused",
            student_code=buggy,
            original_code="def result():\n    return 1\n",
            sabotaged_code=buggy,
            bug_func_name="result",
            bug_func_names=["result"],
            hints_used=0,
        )

    llm_review.assert_not_called()
    assert result["llm_score"] == 0
    assert result["test_score"] == 0
    assert result["total_score"] == 0


def test_llm_prompt_separates_full_diff_minimality_from_scope_penalty():
    with patch.object(scoring, "get_llm") as get_llm:
        get_llm.return_value.invoke.return_value.content = '{"score": 90, "explanation": "Focused fix."}'
        scoring.llm_score_submission(
            changed_funcs=[],
            test_before_passed=0,
            test_before_total=1,
            test_after_passed=1,
            test_after_total=1,
            test_output="PASS",
            submission_diff="+print('extra')",
            unrelated_functions=["debug_dump"],
            scope_penalty=2,
        )

    human_text = get_llm.return_value.invoke.call_args.args[0][1].content
    assert "+print('extra')" in human_text
    assert "Deduction: 2 points" in human_text
    assert "debug_dump" in human_text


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