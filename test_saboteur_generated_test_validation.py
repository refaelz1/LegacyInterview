import ast
import json
import pytest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from architect.challenge_deployer import _format_test_args
from llm_config import LLMQuotaExceededError, llm_quota_error_message
@pytest.mark.parametrize("code", ["insufficient_quota", "credit_balance_exhausted"])
def test_candidate_picker_stops_on_exhausted_credits_without_exposing_provider_details(code):
    class ProviderError(Exception):
        body = {"error": {"code": code, "type": "insufficient_quota"}}

    model = Mock()
    model.invoke.side_effect = ProviderError("private-provider-details")
    source = "def total(values):\n    result = 0\n    for value in values:\n        if value > 0:\n            result += value\n    return result\n"
    with pytest.raises(LLMQuotaExceededError, match="credit balance is exhausted") as caught:
        _pick_simple_functions(source, 1, model)
    assert "private-provider-details" not in str(caught.value)
    model.invoke.assert_called_once()


def test_temporary_rate_limit_is_not_reported_as_empty_credit_balance():
    class ProviderError(Exception):
        body = {"code": "rate_limit_exceeded", "type": "requests"}

    assert llm_quota_error_message(ProviderError("HTTP 429: too many requests")) is None
from architect.saboteur import (
    _extract_function_source,
    _GenerationUsageTracker,
    _has_only_case_changes,
    _has_only_return_value_changes,
    _has_revealing_comment,
    _generate_tests_for_function,
    _inject_bug_into_function,
    _is_supported_test_args,
    _pick_simple_functions,
    _meets_bug_detection_threshold,
    _persist_generation_telemetry,
    _sabotage_one_helper,
    _stable_result_repr,
    _try_exec,
    inflate_hierarchy,
    saboteur_init,
    verify_sabotage,
)


def test_sabotage_helper_uses_bug_first_pipeline_by_default(monkeypatch):
    monkeypatch.delenv("CHALLENGE_PIPELINE", raising=False)
    with patch("architect.saboteur._bug_first_sabotage_one_helper", return_value=("source", {})) as bug_first:
        result = _sabotage_one_helper(
            bug_func_name="target",
            current_source="def target(value):\n    return value\n",
            surface_func_name="target",
            surface_source="",
            instructions="",
            llm=object(),
            indirect_mode=False,
        )

    assert result == ("source", {})
    bug_first.assert_called_once()


def test_generation_usage_tracker_counts_tokens_and_failed_calls():
    usage = {"llm_calls": 0, "failed_llm_calls": 0, "input_tokens": 0, "output_tokens": 0}
    response = SimpleNamespace(usage_metadata={"input_tokens": 120, "output_tokens": 35})
    llm = Mock()
    llm.invoke.side_effect = [response, RuntimeError("provider unavailable")]
    tracked = _GenerationUsageTracker(llm, usage)

    assert tracked.invoke([]) is response
    with pytest.raises(RuntimeError, match="provider unavailable"):
        tracked.invoke([])

    assert usage == {"llm_calls": 2, "failed_llm_calls": 1, "input_tokens": 120, "output_tokens": 35}


def test_bug_injection_prompt_includes_the_future_bug_first_test_contract():
    llm = Mock()
    llm.invoke.return_value = SimpleNamespace(content=json.dumps({
        "sabotaged_function_code": "def target(value):\n    return value + 1\n",
        "bug_description": "Adds one to the returned value.",
    }))

    result = _inject_bug_into_function(
        func_source="def target(value):\n    return value\n",
        func_name="target",
        llm=llm,
        test_cases=[],
        original_results={},
    )

    assert result is not None
    system_prompt = llm.invoke.call_args.args[0][0].content
    assert "BUG-FIRST CONTRACT" in system_prompt
    assert "exactly 10 valid, diverse" in system_prompt
    assert "at least 6 of those 10" in system_prompt
    assert "none of the cases crashes" in system_prompt


def test_generation_telemetry_persists_failures_and_usage():
    state = {
        "generation_id": "generation-1",
        "generation_usage": {"llm_calls": 3, "failed_llm_calls": 1, "input_tokens": 1200, "output_tokens": 350},
    }
    failures = [{"stage": "test_generation", "failure_code": "invalid_json"}]
    with patch.dict("os.environ", {"LLM_PROVIDER": "openai", "LLM_MODEL": "gpt-4o"}), patch(
        "supabase_generation_prompts.record_generation_failures"
    ) as record_failures, patch("supabase_generation_prompts.record_generation_event") as record_usage:
        _persist_generation_telemetry(state, failures)

    record_failures.assert_called_once_with("generation-1", failures)
    record_usage.assert_called_once_with(
        "generation-1",
        "architect",
        "llm_usage",
        payload={
            "llm_calls": 3,
            "failed_llm_calls": 1,
            "input_tokens": 1200,
            "output_tokens": 350,
            "provider": "openai",
            "model": "gpt-4o",
        },
    )


def test_saboteur_caps_candidate_attempts_across_candidate_files(tmp_path):
    function_names = [f"candidate_{index}" for index in range(12)]
    source = "\n\n".join(f"def {name}(value):\n    return value + {index}" for index, name in enumerate(function_names))
    candidate_files = []
    for index in range(3):
        candidate_file = tmp_path / f"candidate_{index}.py"
        candidate_file.write_text(source, encoding="utf-8")
        candidate_files.append(str(candidate_file))

    state = {
        "target_file": candidate_files[0],
        "candidate_files": candidate_files,
        "nesting_level": 5,
        "num_bugs": 2,
        "generation_id": "generation-budget-test",
        "generation_failures": [],
    }
    picker = Mock(side_effect=lambda _source, count, *_args, **_kwargs: function_names[:count])
    with patch("architect.saboteur.get_llm", return_value=object()), patch(
        "architect.saboteur._pick_simple_functions", picker
    ), patch("architect.saboteur._sabotage_one_helper", return_value=(None, None)) as attempt, patch(
        "architect.saboteur._persist_generation_telemetry"
    ), pytest.raises(RuntimeError, match="Failed to inject 2 bugs"):
        saboteur_init(state)

    assert attempt.call_count == 12
    assert picker.call_count == 2


def test_candidate_with_too_few_runnable_tests_is_skipped_before_injection():
    test_cases = [{"args": f"({index}, {index + 1})"} for index in range(5)]
    test_cases.append({"args": "(1,)"})
    results = {case["args"]: (True, "3") for case in test_cases[:5]}
    results[test_cases[-1]["args"]] = (False, "ERROR:TypeError: missing argument")

    with patch.dict("os.environ", {"CHALLENGE_PIPELINE": "legacy"}, clear=False), patch("architect.saboteur._generate_tests_for_function", return_value={"test_cases": test_cases}), patch(
        "architect.saboteur._execute_tests_on_source", return_value=results
    ), patch("architect.saboteur._inject_bug_into_function") as inject_bug:
        result = _sabotage_one_helper(
            bug_func_name="add",
            current_source="def add(left, right):\n    return left + right\n",
            surface_func_name="add",
            surface_source="",
            instructions="",
            llm=object(),
            indirect_mode=False,
        )

    assert result == (None, None)
    inject_bug.assert_not_called()


def test_hierarchy_inflation_skips_function_with_default_parameters():
    source = "def clamp(value, minimum=0):\n    return max(value, minimum)\n"
    tests = {"clamp": [{"args": "(-1,)"}]}
    state = {
        "sabotaged_code": source,
        "target_file": "sample.py",
        "nesting_level": 2,
        "sabotaged_functions": ["clamp"],
        "bug_specific_tests": tests,
        "all_bug_data": [{"function_name": "clamp"}],
        "bug_func_names": ["clamp"],
        "bug_func_sources_list": [source],
        "original_bug_func_sources_list": [source],
        "original_code": source,
    }

    result = inflate_hierarchy(state)

    assert result["sabotaged_code"] == source
    assert result["function_name"] == "clamp"
    assert result["bug_specific_tests"] == tests


def test_function_execution_does_not_run_repository_main_block():
    source = (
        "def target():\n    return 42\n\n"
        "if __name__ == '__main__':\n"
        "    raise RuntimeError('interactive entry point must not run')\n"
    )

    succeeded, result = _try_exec(source, "target", "()")

    assert succeeded
    assert result == "42"


def test_function_execution_survives_exception_with_broken_string_method():
    source = (
        "class BrokenMessageError(Exception):\n"
        "    def __str__(self):\n"
        "        raise RuntimeError('cannot format exception')\n\n"
        "def target():\n"
        "    raise BrokenMessageError()\n"
    )

    succeeded, result = _try_exec(source, "target", "()")

    assert not succeeded
    assert result == "ERROR:BrokenMessageError: <exception message unavailable>"


def test_function_execution_times_out_for_infinite_loop():
    if not hasattr(__import__('signal'), 'SIGALRM'):
        return
    source = "def target():\n    while True:\n        pass\n"
    succeeded, result = _try_exec(source, "target", "()")
    assert not succeeded
    assert result.startswith("ERROR:TimeoutError:")


def test_function_execution_is_safe_in_worker_thread():
    import threading

    outcome = []

    def run_in_worker():
        outcome.append(_try_exec("def target():\n    return 42\n", "target", "()"))

    worker = threading.Thread(target=run_in_worker)
    worker.start()
    worker.join(timeout=5)

    assert not worker.is_alive()
    assert outcome == [(True, "42")]


def test_function_execution_normalizes_process_specific_object_addresses():
    source = "def target():\n    return object()\n"

    first_success, first_result = _try_exec(source, "target", "()")
    second_success, second_result = _try_exec(source, "target", "()")

    assert first_success and second_success
    assert first_result == second_result == "<object object at 0x<address>>"


def test_function_execution_uses_package_relative_sentinel_imports():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as root:
        package = Path(root) / "samplepkg"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "typeutils.py").write_text(
            "def make_sentinel(name):\n"
            "    class Sentinel:\n"
            "        def __repr__(self): return name\n"
            "    return Sentinel()\n",
            encoding="utf-8",
        )
        source = (
            "try:\n"
            "    from .typeutils import make_sentinel\n"
            "    _MARK = make_sentinel('_KWARG_MARK')\n"
            "except ImportError:\n"
            "    _MARK = object()\n"
            "def target(): return _MARK\n"
        )
        module_path = package / "cacheutils.py"

        succeeded, result = _try_exec(source, "target", "()", str(module_path))

    assert succeeded
    assert result == "_KWARG_MARK"


def test_candidate_picker_skips_zero_argument_entry_points():
    source = (
        "def main():\n"
        "    value = 0\n"
        "    if value == 0:\n"
        "        value = 1\n"
        "    value += 2\n"
        "    return value\n"
    )

    assert _pick_simple_functions(source, 1, llm=object()) == []


def test_candidate_picker_fills_partial_model_selection_with_ast_candidates():
    source = "\n\n".join(
        f"def {name}(value):\n"
        "    result = value\n"
        "    if result > 2:\n"
        "        result = result - 1\n"
        "    result = result + 3\n"
        "    return result"
        for name in ("first", "second", "third")
    )
    response = SimpleNamespace(content='{"selected_functions": ["first"]}')
    llm = Mock(invoke=Mock(return_value=response))

    selected = _pick_simple_functions(source, 3, llm)

    assert len(selected) == 3
    assert selected[0] == "first"
    assert set(selected) == {"first", "second", "third"}


def test_sabotage_validator_rejects_case_only_ast_changes():
    original = 'def normalize(value):\n    return value == "ready"\n'
    case_only = 'def normalize(Value):\n    return Value == "READY"\n'
    meaningful = 'def normalize(value):\n    return value != "ready"\n'

    assert _has_only_case_changes(original, case_only)
    assert not _has_only_case_changes(original, meaningful)


def test_sabotage_validator_distinguishes_return_only_from_intermediate_changes():
    original = "def normalize(value):\n    cleaned = value.strip()\n    return cleaned\n"
    return_only = "def normalize(value):\n    cleaned = value.strip()\n    return cleaned.lower()\n"
    intermediate = "def normalize(value):\n    cleaned = value.strip().lower()\n    return cleaned\n"

    assert _has_only_return_value_changes(original, return_only)
    assert not _has_only_return_value_changes(original, intermediate)


def test_sabotage_validator_rejects_revealing_inline_comment_on_bug_line():
    original = "def configure(gs):\n    gs['port'] = 8000\n    return gs\n"
    injected = "def configure(gs):\n    gs['port'] = None  # Bug injected: Always set port to None\n    return gs\n"

    assert _has_revealing_comment(original, injected)


def test_sabotage_validator_rejects_any_new_inline_comment_on_changed_line():
    original = "def configure(gs):\n    gs['port'] = 8000\n    return gs\n"
    injected = "def configure(gs):\n    gs['port'] = None  # Preserve the expected default\n    return gs\n"

    assert _has_revealing_comment(original, injected)


def test_sabotage_validator_allows_unrevealing_standalone_comment_elsewhere():
    original = "def configure(gs):\n    value = 8000\n    gs['port'] = value\n    return gs\n"
    injected = (
        "def configure(gs):\n"
        "    # Keep configuration values easy to inspect.\n"
        "    value = 8000\n"
        "    gs['port'] = None\n"
        "    return gs\n"
    )

    assert not _has_revealing_comment(original, injected)


def test_sabotage_verification_keeps_only_baseline_guards_that_still_pass():
    state = {
        "sabotaged_code": "def target(value): return value\n",
        "target_file": "sample.py",
        "bug_specific_tests": {
            "target": [
                {"args": "(1,)", "expected": "1", "expected_is_repr": True, "detects_bug": False},
                {"args": "(2,)", "expected": "3", "expected_is_repr": True, "detects_bug": True},
                {"args": "(4,)", "expected": "5", "expected_is_repr": True, "detects_bug": True},
            ],
        },
    }
    with patch("architect.saboteur._try_exec", side_effect=[
        (True, "1"), (True, "2"), (True, "4"),
    ]):
        verified = verify_sabotage(state)

    assert verified["bug_specific_tests"]["target"][0]["detects_bug"] is False
    assert len(verified["bug_specific_tests"]["target"]) == 3
    assert verified["baseline_passing_test_count"] == 1


def test_saboteur_selects_two_baseline_passing_guards_without_losing_detection_cases(tmp_path):
    source = "def target(value):\n    return value if value > 0 else 0\n"
    sabotaged = "def target(value):\n    return value - 1 if value > 0 else 0\n"
    source_path = tmp_path / "sample.py"
    source_path.write_text(source, encoding="utf-8")
    test_cases = [{"args": f"({value},)"} for value in (1, 2, 3, 4, 5, 6, -1, -2)]
    state = {
        "candidate_files": [str(source_path)],
        "target_file": str(source_path),
        "num_bugs": 1,
        "nesting_level": 1,
        "refactoring_enabled": False,
        "debug_mode": False,
    }
    bug_data = {
        "test_cases": test_cases,
        "bug_description": "Positive values are decremented.",
        "_debug_func_name": "target",
        "_debug_func_source": source,
        "_debug_sabot_func": sabotaged,
    }
    with patch.dict("os.environ", {"CHALLENGE_PIPELINE": "legacy"}, clear=False), patch("architect.saboteur.get_llm", return_value=object()), patch(
        "architect.saboteur._pick_simple_functions", return_value=["target"]
    ), patch("architect.saboteur._sabotage_one_helper", return_value=(sabotaged, bug_data)), patch(
        "architect.saboteur.random.randint", return_value=2
    ):
        result = saboteur_init(state)

    generated_tests = result["bug_specific_tests"]["target"]
    guards = [test for test in generated_tests if test.get("detects_bug") is False]
    detecting = [test for test in generated_tests if test.get("detects_bug") is not False]
    assert result["baseline_passing_test_count"] == 2
    assert len(guards) == 2
    assert len(detecting) == 6


@pytest.mark.parametrize("pipeline", ["legacy", "bug_first"])
@pytest.mark.parametrize("second_change, accepted", [("return helper(value) + 2", True), ("return value", False)])
def test_saboteur_uses_clean_baseline_for_dependent_bugs(tmp_path, pipeline, second_change, accepted):
    source = "def helper(value):\n    return value\n\ndef target(value):\n    return helper(value)\n"
    source_path = tmp_path / "sample.py"
    source_path.write_text(source, encoding="utf-8")
    cases = [{"args": f"({value},)"} for value in range(10)]

    def fake_sabotage(**kwargs):
        current_source = kwargs["current_source"]
        name = kwargs["bug_func_name"]
        original_function, _, _ = _extract_function_source(current_source, name)
        if name == "helper":
            new_source = current_source.replace("    return value\n", "    return value + 1\n", 1)
        else:
            new_source = current_source.replace("return helper(value)", second_change)
        buggy_function, _, _ = _extract_function_source(new_source, name)
        detects_bug = name == "helper" or second_change != "return value"
        split_cases = [
            {
                **case,
                "expected": str(ast.literal_eval(case["args"])[0]),
                "expected_is_repr": True,
                "detects_bug": detects_bug,
            }
            for case in cases
        ]
        return new_source, {
            "test_cases": cases,
            "public_tests": split_cases[:5],
            "secret_tests": split_cases[5:],
            "bug_description": "Changed result.",
            "_debug_func_name": name,
            "_debug_func_source": original_function,
            "_debug_sabot_func": buggy_function,
        }

    state = {
        "candidate_files": [str(source_path)],
        "target_file": str(source_path),
        "num_bugs": 2,
        "nesting_level": 1,
        "refactoring_enabled": False,
        "debug_mode": False,
    }
    with patch.dict("os.environ", {"CHALLENGE_PIPELINE": pipeline}), patch(
        "architect.saboteur.get_llm", return_value=object()
    ), patch("architect.saboteur._pick_simple_functions", return_value=["helper", "target"]), patch(
        "architect.saboteur._sabotage_one_helper", side_effect=fake_sabotage
    ):
        if not accepted:
            with pytest.raises(RuntimeError, match="Failed to inject 2 bugs"):
                saboteur_init(state)
            return
        result = saboteur_init(state)

    expected_test_count = 10
    assert [test["expected"] for test in result["bug_specific_tests"]["target"]] == [
        str(value) for value in range(expected_test_count)
    ]


def test_saboteur_does_not_mix_functions_from_different_candidate_files(tmp_path):
    import ast

    sources = {
        "first": "def first(value):\n    if value < 0:\n        return 0\n    return value\n",
        "second": (
            "def second(value):\n    if value < 0:\n        return 0\n    return value\n\n"
            "def third(value):\n    if value < 0:\n        return 0\n    return value\n"
        ),
    }
    paths = []
    for file_name, source in sources.items():
        path = tmp_path / f"{file_name}.py"
        path.write_text(source, encoding="utf-8")
        paths.append(str(path))

    def fake_sabotage(**kwargs):
        current_source = kwargs["current_source"]
        func_name = kwargs["bug_func_name"]
        function_source, start, end = _extract_function_source(current_source, func_name)
        buggy_function = function_source.replace("return value\n", "return value + 1\n")
        lines = current_source.splitlines(keepends=True)
        buggy_source = "".join(lines[:start]) + buggy_function + "\n" + "".join(lines[end:])
        cases = [{"args": f"({value},)"} for value in (1, 2, 3, 4, 5, 6, -1, -2)]
        return buggy_source, {
            "test_cases": cases,
            "public_tests": [{**test, "detects_bug": True} for test in cases[:5]],
            "secret_tests": [{**test, "detects_bug": True} for test in cases[5:]],
            "bug_description": f"Increment {func_name} results.",
            "_debug_func_name": func_name,
            "_debug_func_source": function_source,
            "_debug_sabot_func": buggy_function,
        }

    state = {
        "candidate_files": paths,
        "target_file": paths[0],
        "num_bugs": 2,
        "nesting_level": 1,
        "refactoring_enabled": False,
        "debug_mode": False,
    }
    with patch.dict("os.environ", {"CHALLENGE_PIPELINE": "legacy"}), patch("architect.saboteur.get_llm", return_value=object()), patch(
        "architect.saboteur._pick_simple_functions", side_effect=[["first"], ["second", "third"]]
    ), patch("architect.saboteur.random.shuffle"), patch(
        "architect.saboteur._try_exec", side_effect=lambda code, func_name, *_args, **_kwargs: (
            True,
            "bug" if any(
                candidate in _extract_function_source(str(code), func_name)[0]
                for candidate in ("return value + 1", "return helper(value) + 2", "return helper(value)+2")
            ) else "original",
        )
    ), patch("architect.saboteur._sabotage_one_helper", side_effect=fake_sabotage
    ):
        result = saboteur_init(state)

    assert result["target_file"] == paths[1]
    assert result["sabotaged_functions"] == ["second", "third"]
    assert set(result["bug_specific_tests"]) == {"second", "third"}


def test_injector_retries_return_only_candidate_when_internal_change_is_preferred():
    original = "def normalize(value):\n    cleaned = value.strip()\n    return cleaned\n"
    return_only = "def normalize(value):\n    cleaned = value.strip()\n    return cleaned.lower()\n"
    intermediate = "def normalize(value):\n    cleaned = value.strip().lower()\n    return cleaned\n"
    responses = [
        SimpleNamespace(content=json.dumps({"sabotaged_function_code": return_only, "bug_description": "Changes returned casing."})),
        SimpleNamespace(content=json.dumps({"sabotaged_function_code": intermediate, "bug_description": "Normalizes too aggressively."})),
    ]
    llm = SimpleNamespace(invoke=Mock(side_effect=responses))

    with patch("architect.saboteur.SystemMessage"):
        result = _inject_bug_into_function(
            func_source=original,
            func_name="normalize",
            llm=llm,
            require_internal_change=True,
        )

    assert result["sabotaged_function_code"] == intermediate
    assert llm.invoke.call_count == 2
    retry_messages = llm.invoke.call_args_list[1].args[0]
    assert "only modified the return value" in retry_messages[1].content


def test_bug_first_injector_prompt_uses_six_of_ten_detection_target():
    function_source = "def target(value):\n    return value\n"
    tests = [{"args": f"({index},)"} for index in range(10)]
    original_results = {test["args"]: (True, str(index)) for index, test in enumerate(tests)}
    llm = Mock()
    llm.invoke.return_value = SimpleNamespace(content="not json")

    _inject_bug_into_function(
        func_source=function_source,
        func_name="target",
        llm=llm,
        test_cases=tests,
        original_results=original_results,
        minimum_detecting_tests=6,
    )

    prompt = llm.invoke.call_args.args[0][1].content
    assert "AT LEAST 6 of these 10 tests" in prompt


def test_bug_first_variant_flags_fail_closed_and_validates_contract():
    import os
    from unittest.mock import patch
    from architect.bug_first_pipeline import get_challenge_pipeline_variant, validate_challenge_contract

    with patch.dict(os.environ, {}, clear=True):
        assert get_challenge_pipeline_variant() == "bug_first"

    with patch.dict(os.environ, {"CHALLENGE_PIPELINE": "legacy"}, clear=False):
        assert get_challenge_pipeline_variant() == "legacy"

    with patch.dict(os.environ, {"CHALLENGE_PIPELINE": "unknown"}, clear=False):
        assert get_challenge_pipeline_variant() == "legacy"

    valid_result = {
        "target_file": "sample.py",
        "sabotaged_code": "def target(value):\n    return 0\n",
        "public_tests": [{"args": f"({i},)"} for i in range(3)],
        "secret_tests": [{"args": f"({i + 3},)"} for i in range(3)],
    }
    assert validate_challenge_contract(valid_result) == (True, "")

    missing_secret = {**valid_result, "secret_tests": valid_result["secret_tests"][:2]}
    valid, reason = validate_challenge_contract(missing_secret)
    assert not valid
    assert "3 secret" in reason


def test_bug_first_helper_accepts_six_detecting_tests_and_splits_three_three():
    from architect.saboteur import _bug_first_sabotage_one_helper

    current = "def target(value):\n    return value\n"
    buggy = "def target(value):\n    return 0\n"
    test_cases = [{"args": f"({i},)", "correct_output": str(i)} for i in range(10)]

    def execute(source, _name, _data, **_kwargs):
        results = {}
        for case in test_cases:
            value = ast.literal_eval(case["args"])[0]
            actual = 0 if "return 0" in source and 1 <= value <= 6 else value
            results[case["args"]] = (True, str(actual))
        return results

    with patch(
        "architect.saboteur._inject_bug_into_function",
        return_value={"sabotaged_function_code": buggy, "bug_description": "Returns zero."},
    ) as inject_bug, patch(
        "architect.saboteur._generate_tests_for_function",
        return_value={"test_cases": test_cases},
    ), patch(
        "architect.saboteur._execute_tests_on_source",
        side_effect=execute,
    ):
        candidate, data = _bug_first_sabotage_one_helper(
            bug_func_name="target",
            current_source=current,
            surface_func_name="target",
            surface_source="",
            instructions="",
            llm=object(),
            indirect_mode=False,
        )

    assert candidate is not None
    assert data is not None
    assert len(data["detecting_tests"]) == 6
    assert len(data["public_tests"]) == 5
    assert len(data["secret_tests"]) == 5
    assert sum(test["detects_bug"] for test in data["public_tests"]) >= 3
    assert sum(test["detects_bug"] for test in data["secret_tests"]) >= 3
    assert sum(not test["detects_bug"] for test in data["public_tests"] + data["secret_tests"]) == 4
    assert len(inject_bug.call_args.kwargs["test_cases"]) == 10
    assert len(inject_bug.call_args.kwargs["original_results"]) == 10
    assert all(result[0] for result in inject_bug.call_args.kwargs["original_results"].values())


def test_bug_first_retry_includes_unchanged_cases_for_next_bug_candidate():
    from architect.saboteur import _bug_first_sabotage_one_helper

    current = "def target(value):\n    return value\n"
    buggy_five = "def target(value):\n    return value + 100 if value <= 5 else value\n"
    buggy_six = "def target(value):\n    return value + 100 if value <= 6 else value\n"
    tests = [{"args": f"({value},)"} for value in range(1, 11)]

    def execute(source, _name, _data, **_kwargs):
        altered_through = 6 if "value <= 6" in source else 5 if "value <= 5" in source else 0
        return {
            case["args"]: (
                True,
                str(value + 100 if value <= altered_through else value),
            )
            for value, case in enumerate(tests, start=1)
        }

    with patch("architect.saboteur._generate_tests_for_function", return_value={"test_cases": tests}), patch(
        "architect.saboteur._execute_tests_on_source", side_effect=execute
    ), patch("architect.saboteur._inject_bug_into_function", side_effect=[
        {"sabotaged_function_code": buggy_five, "bug_description": "Changes five results."},
        {"sabotaged_function_code": buggy_six, "bug_description": "Changes six results."},
    ]) as inject_bug:
        candidate, result = _bug_first_sabotage_one_helper(
            bug_func_name="target", current_source=current, surface_func_name="target",
            surface_source="", instructions="", llm=object(), indirect_mode=False,
        )

    assert candidate is not None
    assert result is not None
    assert len(result["detecting_tests"]) == 6
    feedback = inject_bug.call_args_list[1].kwargs["retry_feedback"]
    assert "(6,) -> original 6, candidate 6" in feedback


def test_test_argument_parser_rejects_executable_expressions():
    import tempfile
    from pathlib import Path

    with tempfile.TemporaryDirectory() as root:
        marker = Path(root) / "should-not-exist"
        expression = f"__import__('pathlib').Path({str(marker)!r}).touch()"

        try:
            _format_test_args(expression)
        except ValueError:
            pass
        else:
            raise AssertionError("Non-literal test arguments should be rejected")

        assert not marker.exists()

        success, _ = _try_exec(
            "def target():\n    return 42\n",
            "target",
            expression,
        )
        assert not success
        assert not marker.exists()


def test_test_argument_parser_wraps_scalar_literals_as_one_argument():
    assert _format_test_args("42") == "(42,)"
    assert _format_test_args("(1, 2)") == "(1, 2)"


def test_malformed_ordinal_expected_values_are_rejected():
    from architect.saboteur import _canonical_ordinal_expected

    assert _canonical_ordinal_expected("1nd", "(1,)" ) == "1st"
    assert _canonical_ordinal_expected("2rd", "(2,)" ) == "2nd"
    assert _canonical_ordinal_expected("3th", "(3,)" ) == "3rd"
    assert _canonical_ordinal_expected("21nd", "(21,)" ) == "21st"
    assert _canonical_ordinal_expected("22rd", "(22,)" ) == "22nd"
    assert _canonical_ordinal_expected("wrong", "(1,)" ) == "wrong"

    from architect.saboteur import _has_malformed_ordinal_expected
    assert _has_malformed_ordinal_expected("1nd", "(1,)")
    assert _has_malformed_ordinal_expected("22rd", "(22,)")
    assert not _has_malformed_ordinal_expected("21st", "(21,)")


def test_test_generation_only_keeps_supported_literal_args():
    assert _is_supported_test_args("([1, 2], {'key': True})")
    assert not _is_supported_test_args("__import__('os').system('whoami')")
    assert not _is_supported_test_args("object()")


def test_test_generation_filters_unsupported_model_arguments():
    test_cases = [{"args": f"({index},)", "correct_output": str(index)} for index in range(20)]
    test_cases.append({"args": "__import__('os').system('whoami')", "correct_output": "0"})
    response = SimpleNamespace(content=json.dumps({"test_cases": test_cases}))
    llm = SimpleNamespace(invoke=Mock(return_value=response))

    with patch(
        "architect.saboteur._test_case_diversity_signature",
        side_effect=lambda args: f"pattern-{ast.literal_eval(args)[0] % 4}",
    ):
        result = _generate_tests_for_function(
            func_source="def target(value):\n    return value\n",
            func_name="target",
            surface_func_name="target",
            surface_source="",
            llm=llm,
            indirect_mode=False,
        )

    assert result is not None
    assert len(result["test_cases"]) == 20
    assert all(_is_supported_test_args(case["args"]) for case in result["test_cases"])


def test_test_generation_retry_includes_validation_feedback_and_approved_supplement():
    incomplete = [{"args": f"({index},)"} for index in range(10)]
    complete = [{"args": f"({index},)"} for index in range(20)]
    llm = SimpleNamespace(invoke=Mock(side_effect=[
        SimpleNamespace(content=json.dumps({"test_cases": incomplete})),
        SimpleNamespace(content=json.dumps({"test_cases": complete})),
    ]))

    with patch(
        "architect.saboteur._test_case_diversity_signature",
        side_effect=lambda args: f"pattern-{ast.literal_eval(args)[0] % 4}",
    ):
        result = _generate_tests_for_function(
            func_source="def target(value):\n    return value\n",
            func_name="target",
            surface_func_name="target",
            surface_source="",
            llm=llm,
            indirect_mode=False,
            prompt_supplement="Use input collections too.",
            prompt_revision=3,
        )

    assert result is not None
    first_messages = llm.invoke.call_args_list[0].args[0]
    retry_messages = llm.invoke.call_args_list[1].args[0]
    assert "Use input collections too." in first_messages[0].content
    assert "10 supported tests" in retry_messages[1].content
    assert "at least 4 different input-shape families" in retry_messages[1].content


def test_test_generation_never_retries_more_than_twice():
    incomplete = [{"args": f"({index},)"} for index in range(10)]
    response = SimpleNamespace(content=json.dumps({"test_cases": incomplete}))
    llm = SimpleNamespace(invoke=Mock(return_value=response))

    with patch(
        "architect.saboteur._test_case_diversity_signature",
        side_effect=lambda args: f"pattern-{ast.literal_eval(args)[0] % 4}",
    ):
        result = _generate_tests_for_function(
            func_source="def target(value):\n    return value\n",
            func_name="target",
            surface_func_name="target",
            surface_source="",
            llm=llm,
            indirect_mode=False,
            target_test_count=25,
        )

    assert result is None
    assert llm.invoke.call_count == 2


def test_bug_first_test_generation_requires_ten_distinct_cases():
    cases = [{"args": f"({index},)"} for index in range(10)]
    llm = SimpleNamespace(invoke=Mock(return_value=SimpleNamespace(content=json.dumps({"test_cases": cases}))))
    with patch(
        "architect.saboteur._test_case_diversity_signature",
        side_effect=lambda args: f"pattern-{ast.literal_eval(args)[0] % 4}",
    ):
        result = _generate_tests_for_function(
            func_source="def target(value):\n    return value\n",
            func_name="target",
            surface_func_name="target",
            surface_source="",
            llm=llm,
            indirect_mode=False,
            target_test_count=10,
            min_accepted_test_count=10,
        )

    assert result is not None
    assert len(result["test_cases"]) == 10
    assert "EXACTLY 10 test cases" in llm.invoke.call_args.args[0][0].content


def test_test_generation_reports_progress_while_generating_and_validating():
    from architect.saboteur import _generate_tests_for_function

    cases = [{"args": f"({index},)"} for index in range(16)]
    llm = SimpleNamespace(invoke=Mock(return_value=SimpleNamespace(content=json.dumps({"test_cases": cases}))))
    progress = Mock()
    with patch(
        "architect.saboteur._test_case_diversity_signature",
        side_effect=lambda args: f"pattern-{ast.literal_eval(args)[0] % 4}",
    ):
        result = _generate_tests_for_function(
            func_source="def target(value):\n    return value\n",
            func_name="target",
            surface_func_name="target",
            surface_source="",
            llm=llm,
            indirect_mode=False,
            target_test_count=16,
            progress_callback=progress,
            progress_start=38,
        )

    assert result is not None
    messages = [call.args[1] for call in progress.call_args_list]
    system_prompt = llm.invoke.call_args.args[0][0].content
    assert "EXACTLY 16 test cases" in system_prompt
    assert "EXACTLY 25" not in system_prompt
    assert "at least 4 different input-shape families" in llm.invoke.call_args_list[0].args[0][0].content
    assert messages[0] == "Generating test candidates (attempt 1/2)"
    assert "Checking test response" in messages[1]
    assert messages[-1] == "Accepted 16 candidate tests"


def test_bug_detection_requires_at_least_half_of_valid_tests():
    assert _meets_bug_detection_threshold(6, 3)
    assert not _meets_bug_detection_threshold(6, 2)
    assert _meets_bug_detection_threshold(5, 3)
    assert not _meets_bug_detection_threshold(5, 2)
    assert not _meets_bug_detection_threshold(0, 0)


def test_saboteur_preserves_repr_mode_in_deployed_test_cases(tmp_path):
    source_path = tmp_path / "sample.py"
    original = "def target(value):\n    return value\n"
    sabotaged = "def target(value):\n    return None\n"
    source_path.write_text(original, encoding="utf-8")
    generated_tests = [{"args": f"({index},)"} for index in range(6)]
    injected_data = {
        "test_cases": generated_tests,
        "bug_description": "Returns None.",
        "_debug_func_name": "target",
        "_debug_sabot_func": sabotaged,
        "_debug_func_source": original,
    }

    with patch.dict("os.environ", {"CHALLENGE_PIPELINE": "legacy"}, clear=False), patch("architect.saboteur.get_llm", return_value=object()), patch(
        "architect.saboteur._pick_simple_functions", return_value=["target"]
    ), patch("architect.saboteur._sabotage_one_helper", return_value=(sabotaged, injected_data)), patch(
        "architect.saboteur._try_exec",
        side_effect=lambda code, *_args, **_kwargs: (True, "expected" if code == original else "actual"),
    ):
        result = saboteur_init({
            "nesting_level": 1,
            "candidate_files": [str(source_path)],
            "target_file": str(source_path),
            "num_bugs": 1,
        })

    assert result["bug_specific_tests"]["target"][0]["expected_is_repr"] is True


def test_sabotage_verification_requires_every_bug_to_remain_detectable():
    state = {
        "sabotaged_code": "combined",
        "target_file": "sample.py",
        "bug_specific_tests": {
            "still_broken": [{"args": "()", "expected": "1"}],
            "fixed_by_transform": [{"args": "()", "expected": "2"}],
        },
    }
    with patch("architect.saboteur._try_exec", side_effect=[(True, "0"), (True, "2")]):
        with pytest.raises(RuntimeError, match="fixed_by_transform is no longer detected"):
            verify_sabotage(state)


def test_sabotage_verification_discards_cases_that_no_longer_detect_the_bug():
    state = {
        "sabotaged_code": "combined",
        "target_file": "sample.py",
        "bug_specific_tests": {
            "target": [
                {"args": "(1,)", "expected": "1"},
                {"args": "(2,)", "expected": "2"},
            ],
        },
    }
    with patch("architect.saboteur._try_exec", side_effect=[(True, "0"), (True, "2")]):
        verified = verify_sabotage(state)

    assert verified["bug_specific_tests"]["target"] == [{"args": "(1,)", "expected": "1"}]