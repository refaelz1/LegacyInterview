"""
Scoring Engine for the Legacy Code Challenge.

Score breakdown:
    - Test score   : 90% of the weighted score, from public and secret test results
    - LLM grade    : 10% of the weighted score when a model key and quota are available
    - Hint penalty : cumulative deduction per hint used (−2, −6, −12, −20, −30 max)
    - Scope penalty: 2 points per unrelated function changed/added, capped at 6
    - Total        : max(0, weighted score − hint penalty − scope penalty)
"""

import ast
import difflib
import json
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
from pathlib import Path

from llm_config import get_llm, redact_student_text
from langchain_core.messages import SystemMessage, HumanMessage

# Cumulative penalty after N hints used (index = number of hints)
HINT_PENALTY = [0, 2, 6, 12, 20, 30]
UNRELATED_FUNCTION_PENALTY = 2
MAX_UNRELATED_FUNCTION_PENALTY = 6
TEST_SCORE_WEIGHT = 90
LLM_SCORE_WEIGHT = 10


def combine_scores(test_score: int, llm_score: int | None) -> int:
    """Blend deterministic tests and the optional LLM assessment on a 0-100 scale."""
    bounded_test_score = max(0, min(100, int(test_score)))
    if llm_score is None:
        return bounded_test_score
    bounded_llm_score = max(0, min(100, int(llm_score)))
    return round(
        (bounded_test_score * TEST_SCORE_WEIGHT + bounded_llm_score * LLM_SCORE_WEIGHT) / 100
    )


def _baseline_aware_test_score(
    before: list[dict] | None,
    after: list[dict] | None,
    fallback_passed: int,
    fallback_total: int,
) -> int:
    fallback = round((fallback_passed / fallback_total) * 100) if fallback_total else 0
    if not before or not after:
        return fallback

    before_status = {test.get("num"): test.get("status") for test in before}
    after_status = {test.get("num"): test.get("status") for test in after}
    if None in before_status or before_status.keys() != after_status.keys():
        return fallback

    bug_tests = {number for number, status in before_status.items() if status != "PASS"}
    if not bug_tests:
        return fallback
    fixed = sum(after_status[number] == "PASS" for number in bug_tests)
    regressions = sum(
        before_status[number] == "PASS" and after_status[number] != "PASS"
        for number in before_status
    )
    return round((fixed / (len(bug_tests) + regressions)) * 100)


# ── Test runner ───────────────────────────────────────────────────────────────

_TEST_ENV_ALLOWLIST = (
    "PATH",
    "HOME",
    "USERPROFILE",
    "HOMEDRIVE",
    "HOMEPATH",
    "SYSTEMROOT",
    "WINDIR",
    "TEMP",
    "TMP",
    "LANG",
    "LC_ALL",
    "TZ",
)
_MAX_TEST_OUTPUT_BYTES = 1024 * 1024

_TEST_RUNNER_BOOTSTRAP = """
import runpy
import sys

try:
    import resource
except ImportError:
    resource = None

if resource is not None:
    limits = (
        ("RLIMIT_CPU", (10, 12)),
        ("RLIMIT_AS", (512 * 1024 * 1024, 512 * 1024 * 1024)),
        ("RLIMIT_FSIZE", (8 * 1024 * 1024, 8 * 1024 * 1024)),
        ("RLIMIT_NOFILE", (64, 64)),
    )
    for name, limit in limits:
        if hasattr(resource, name):
            resource.setrlimit(getattr(resource, name), limit)

runpy.run_path(sys.argv[1], run_name="__main__")
"""


def _student_test_environment() -> dict[str, str]:
    environment = {
        name: os.environ[name]
        for name in _TEST_ENV_ALLOWLIST
        if os.environ.get(name)
    }
    environment.update({
        "PYTHONUTF8": "1",
        "PYTHONIOENCODING": "utf-8",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPYCACHEPREFIX": os.path.join(tempfile.gettempdir(), f"challenge-pycache-{os.urandom(16).hex()}"),
    })
    return environment


def _terminate_test_process_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        try:
            subprocess.run(
                ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                capture_output=True,
                timeout=5,
                check=False,
            )
            return
        except (OSError, subprocess.SubprocessError):
            process.kill()
            return

    try:
        os.killpg(process.pid, signal.SIGKILL)
    except ProcessLookupError:
        pass
    except OSError:
        process.kill()


def _capture_test_output(stream, output: bytearray, truncated: list[bool]) -> None:
    while True:
        try:
            chunk = stream.read(8192)
        except OSError:
            break
        if not chunk:
            break
        remaining = _MAX_TEST_OUTPUT_BYTES - len(output)
        if remaining > 0:
            output.extend(chunk[:remaining])
        if len(chunk) > remaining:
            truncated[0] = True


def _upgrade_legacy_result_comparison(test_file: Path) -> None:
    source = test_file.read_text(encoding="utf-8")
    migration_marker = "# Legacy result comparison migration v3"
    if "comparison_mode" in source or migration_marker in source:
        return

    if "_stable_result_repr" not in source:
        source = source.replace(
            "import json\n",
            "import json\n"
            "import re\n"
            "\n",
            1,
        )
        source = source.replace(
            "import re\n\n",
            "import re\n\n"
            "def _stable_result_repr(value):\n"
            "    text = value if isinstance(value, str) else repr(value)\n"
            "    return re.sub(r'(?<= at )0x[0-9a-fA-F]+(?=>)', '0x<address>', text)\n"
            "\n",
            1,
        )
    if "def _stable_result_repr(value):" not in source:
        return

    if "def _legacy_result_matches(result, expected):" not in source:
        stable_line = "    return re.sub(r'(?<= at )0x[0-9a-fA-F]+(?=>)', '0x<address>', text)\n"
        helper = (
            "\ndef _legacy_result_matches(result, expected):\n"
            "    actual = _stable_result_repr(result)\n"
            "    wanted = _stable_result_repr(expected)\n"
            "    fallback_sentinel = '<object object at 0x<address>>'\n"
            "    if fallback_sentinel in wanted:\n"
            "        actual = actual.replace('_KWARG_MARK', fallback_sentinel)\n"
            "    return actual == wanted\n"
        )
        source = source.replace(stable_line, stable_line + helper, 1)

    # Upgrade the intermediate v2 branch, which could nest two competing checks.
    old_v2_branch = (
        "            if isinstance(result, str):\n"
        "                if isinstance(result, str):\n"
        "                    ok = result == expected\n"
        "                elif isinstance(expected, str):\n"
        "                    ok = _legacy_result_matches(result, expected)\n"
        "                else:\n"
        "                    ok = result == expected\n"
        "            elif isinstance(expected, str):\n"
        "                ok = _stable_result_repr(result) == _stable_result_repr(expected)\n"
        "            else:\n"
        "                ok = result == expected\n"
    )
    new_branch = (
        "            if isinstance(result, str):\n"
        "                ok = result == expected\n"
        "            elif isinstance(expected, str):\n"
        "                ok = _legacy_result_matches(result, expected)\n"
        "            else:\n"
        "                ok = result == expected\n"
    )
    if old_v2_branch in source:
        source = source.replace(old_v2_branch, new_branch, 1)
    else:
        old_v1_branch = (
            "            if isinstance(result, str):\n"
            "                ok = result == expected\n"
            "            elif isinstance(expected, str):\n"
            "                ok = _stable_result_repr(result) == _stable_result_repr(expected)\n"
            "            else:\n"
            "                ok = result == expected\n"
        )
        if old_v1_branch in source:
            source = source.replace(old_v1_branch, new_branch, 1)
        else:
            direct_comparison = re.compile(r"(?m)^(?P<indent>[ \t]*)ok = result == expected[ \t]*$")
            def replace_direct_comparison(match: re.Match[str]) -> str:
                indent = match.group("indent")
                nested = indent + "    "
                return "\n".join((
                    f"{indent}if isinstance(result, str):",
                    f"{nested}ok = result == expected",
                    f"{indent}elif isinstance(expected, str):",
                    f"{nested}ok = _legacy_result_matches(result, expected)",
                    f"{indent}else:",
                    f"{nested}ok = result == expected",
                ))

            source, replacements = direct_comparison.subn(replace_direct_comparison, source, count=1)
            if replacements == 0:
                return

    source = source.replace("import json\n", f"import json\n{migration_marker}\n", 1)
    compile(source, str(test_file), "exec")
    test_file.write_text(source, encoding="utf-8")


def _upgrade_legacy_workspace_imports(test_file: Path, workspace: Path) -> None:
    source = test_file.read_text(encoding="utf-8")
    updated = source
    for statement in ast.parse(source).body:
        if not isinstance(statement, ast.Expr) or not isinstance(statement.value, ast.Call):
            continue
        call = statement.value
        if (
            isinstance(call.func, ast.Attribute)
            and call.func.attr == "insert"
            and isinstance(call.func.value, ast.Attribute)
            and call.func.value.attr == "path"
            and isinstance(call.func.value.value, ast.Name)
            and call.func.value.value.id == "sys"
            and len(call.args) == 2
            and isinstance(call.args[0], ast.Constant)
            and call.args[0].value == 0
            and isinstance(call.args[1], ast.Constant)
            and isinstance(call.args[1].value, str)
        ):
            segment = ast.get_source_segment(source, call)
            if segment:
                updated = updated.replace(segment, f"sys.path.insert(0, {str(workspace.resolve())!r})", 1)
    if updated != source:
        compile(updated, str(test_file), "exec")
        test_file.write_text(updated, encoding="utf-8")


def _upgrade_legacy_profile_runner(test_file: Path) -> None:
    source = test_file.read_text(encoding="utf-8")
    marker = "# Runtime profile comparison and concise diagnostics migration v6"
    if marker in source:
        return

    tree = ast.parse(source)
    normalizer = next((
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_normalize_runtime_repr"
    ), None)
    if normalizer is None or "comparison_mode" not in source:
        return

    import inspect
    from architect.challenge_deployer import (
        _normalize_runtime_repr,
        _runtime_profile_diagnostic,
        _short_test_value,
    )

    lines = source.splitlines(keepends=True)
    lines[normalizer.lineno - 1:normalizer.end_lineno] = [inspect.getsource(_normalize_runtime_repr)]
    source = "".join(lines)
    if "import ast\n" not in source:
        source = source.replace("import json\n", "import json\nimport ast\n", 1)
    if "from typing import Any\n" not in source:
        source = source.replace("import ast\n", "import ast\nfrom typing import Any\n", 1)

    actual_line = "            actual = _normalize_runtime_repr(repr(result)) if comparison_mode == 'repr' else result\n"
    normalize_expected_v1 = "            if comparison_mode == 'repr':\n                expected = _normalize_runtime_repr(expected)\n"
    normalize_profile = (
        "            profile_comparison = False\n"
        "            if comparison_mode != 'repr' and isinstance(result, str) and isinstance(expected, str):\n"
        "                profile_actual = _normalize_runtime_repr(repr(result))\n"
        "                profile_expected = _normalize_runtime_repr(repr(expected))\n"
        "                if profile_actual != repr(result) or profile_expected != repr(expected):\n"
        "                    actual, expected = profile_actual, profile_expected\n"
        "                    profile_comparison = True\n"
        "            elif comparison_mode == 'repr':\n"
        "                expected = _normalize_runtime_repr(expected)\n"
    )
    if normalize_expected_v1 in source:
        source = source.replace(normalize_expected_v1, normalize_profile, 1)
    elif actual_line in source and "profile_comparison = False" not in source:
        source = source.replace(actual_line, actual_line + normalize_profile, 1)

    tree = ast.parse(source)
    short_formatter = next((
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_short_test_value"
    ), None)
    short_source = inspect.getsource(_short_test_value)
    if short_formatter:
        lines = source.splitlines(keepends=True)
        lines[short_formatter.lineno - 1:short_formatter.end_lineno] = [short_source]
        source = "".join(lines)
    else:
        test_function = re.search(r"(?m)^def test_bug\d+\(", source)
        if test_function:
            source = source[:test_function.start()] + short_source + "\n\n" + source[test_function.start():]

    tree = ast.parse(source)
    profile_formatter = next((
        node for node in tree.body
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_runtime_profile_diagnostic"
    ), None)
    profile_source = inspect.getsource(_runtime_profile_diagnostic)
    if profile_formatter:
        lines = source.splitlines(keepends=True)
        lines[profile_formatter.lineno - 1:profile_formatter.end_lineno] = [profile_source]
        source = "".join(lines)
    else:
        short_formatter = next((
            node for node in ast.parse(source).body
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == "_short_test_value"
        ), None)
        if short_formatter:
            lines = source.splitlines(keepends=True)
            lines[short_formatter.end_lineno:short_formatter.end_lineno] = ["\n", profile_source, "\n\n"]
            source = "".join(lines)
        else:
            test_function = re.search(r"(?m)^def test_bug\d+\(", source)
            if test_function:
                source = source[:test_function.start()] + profile_source + "\n\n" + source[test_function.start():]

    old_diagnostics = (
        "                print(f'           args     = {args!r}')\n"
        "                print(f'           expected = {expected}')\n"
        "                print(f'           got      = {result}')\n"
    )
    short_diagnostics = (
        "                expected_display = expected\n"
        "                if comparison_mode == 'repr' or profile_comparison:\n"
        "                    try:\n"
        "                        expected_display = ast.literal_eval(expected)\n"
        "                    except (ValueError, SyntaxError, TypeError):\n"
        "                        pass\n"
        "                print(f'           expected / got = {_short_test_value(expected_display, result)} / {_short_test_value(result, expected_display)}')\n"
    )
    source = source.replace(old_diagnostics, short_diagnostics, 1)
    source = source.replace(
        "# Runtime profile comparison and concise diagnostics migration v2",
        marker,
        1,
    )
    source = source.replace(
        "# Runtime profile comparison and concise diagnostics migration v5",
        marker,
        1,
    )
    source = source.replace(
        "# Runtime profile comparison and concise diagnostics migration v3",
        marker,
        1,
    )
    if marker not in source:
        source = source.replace("import json\n", f"import json\n{marker}\n", 1)

    source = source.replace(
        "            print(f'  Test {j}: {status}')\n",
        "            print(f'  Test {j}: {status} (args={_short_test_value(args, ())})')\n",
        1,
    )
    old_separate_diagnostics = (
        "                print(f'           expected = {_short_test_value(expected_display, result)}')\n"
        "                print(f'           got      = {_short_test_value(result, expected_display)}')\n"
    )
    old_combined_diagnostic = "                print(f'           expected / got = {_short_test_value(expected_display, result)} / {_short_test_value(result, expected_display)}')\n"
    profile_diagnostics = (
        "                profile_diagnostic = _runtime_profile_diagnostic(expected_display, result)\n"
        "                if profile_diagnostic:\n"
        "                    expected_preview, actual_preview = profile_diagnostic\n"
        "                else:\n"
        "                    expected_preview = _short_test_value(expected_display, result)\n"
        "                    actual_preview = _short_test_value(result, expected_display)\n"
        "                print(f'           expected = {expected_preview}')\n"
        "                print(f'           got      = {actual_preview}')\n"
    )
    source = source.replace(old_separate_diagnostics, profile_diagnostics, 1)
    source = source.replace(old_combined_diagnostic, profile_diagnostics, 1)
    compile(source, str(test_file), "exec")
    test_file.write_text(source, encoding="utf-8")


def _run_test_file(workspace_path: str, filename: str) -> dict:
    """Run a private test runner with process and resource limits."""
    workspace = Path(workspace_path)
    requested_test_file = Path(filename)
    test_file = requested_test_file if requested_test_file.is_absolute() else workspace / requested_test_file

    if not test_file.exists():
        return {
            "passed": 0, "total": 0, "score": 0,
            "output": f"Error: {filename} not found in workspace.",
            "all_passed": False,
        }

    try:
        if requested_test_file.name in {"challenge_run_public.py", "challenge_run_secret.py"}:
            _upgrade_legacy_result_comparison(test_file)
            _upgrade_legacy_profile_runner(test_file)
        if requested_test_file.name in {"challenge_run.py", "challenge_run_public.py", "challenge_run_secret.py"}:
            _upgrade_legacy_workspace_imports(test_file, workspace)
        child_env = _student_test_environment()
        process_options = {"start_new_session": True} if os.name != "nt" else {
            "creationflags": getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
        }
        process = subprocess.Popen(
            [sys.executable, "-c", _TEST_RUNNER_BOOTSTRAP, str(test_file)],
            cwd=str(workspace),
            env=child_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            **process_options,
        )
        captured_output = bytearray()
        output_truncated = [False]
        output_reader = threading.Thread(
            target=_capture_test_output,
            args=(process.stdout, captured_output, output_truncated),
            daemon=True,
        )
        output_reader.start()
        try:
            process.wait(timeout=15)
        except subprocess.TimeoutExpired:
            _terminate_test_process_tree(process)
            try:
                process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                process.kill()
                try:
                    process.wait(timeout=1)
                except subprocess.TimeoutExpired:
                    pass
            output_reader.join(timeout=2)
            return {
                "passed": 0, "total": 0, "score": 0,
                "output": "Error: Tests timed out (possible infinite loop).",
                "all_passed": False,
            }
        if os.name != "nt":
            _terminate_test_process_tree(process)
        output_reader.join(timeout=2)
        if output_reader.is_alive():
            process.stdout.close()
            output_reader.join(timeout=1)
        output = captured_output.decode("utf-8", errors="replace")
        if output_truncated[0]:
            output += "\n[Output truncated after 1 MiB.]"
    except Exception as exc:
        return {
            "passed": 0, "total": 0, "score": 0,
            "output": f"Error running tests: {exc}",
            "all_passed": False,
        }

    marker = "__CHALLENGE_RESULT__"
    result_lines = [line[len(marker):] for line in output.splitlines() if line.startswith(marker)]
    if process.returncode != 0 or len(result_lines) != 1:
        return {
            "passed": 0, "total": 0, "score": 0,
            "output": output.strip() or "Error: test runner did not return one structured result.",
            "all_passed": False,
            "per_test": [],
        }

    try:
        structured = json.loads(result_lines[0])
        per_test = structured["per_test"]
        total = int(structured["total"])
        passed = int(structured["passed"])
        statuses = [test["status"] for test in per_test]
        valid_statuses = {"PASS", "FAIL", "CRASH"}
        if (
            not isinstance(per_test, list)
            or total != len(per_test)
            or not 0 <= passed <= total
            or any(status not in valid_statuses for status in statuses)
            or passed != sum(status == "PASS" for status in statuses)
        ):
            raise ValueError("Inconsistent test result counts")
        if any(not isinstance(test.get("num"), int) for test in per_test):
            raise ValueError("Invalid test result number")
    except (json.JSONDecodeError, KeyError, TypeError, ValueError):
        return {
            "passed": 0, "total": 0, "score": 0,
            "output": output.strip() or "Error: test runner returned an invalid structured result.",
            "all_passed": False,
            "per_test": [],
        }

    from architect.private_artifacts import private_workspace_dir

    result_directory = private_workspace_dir(workspace) / "test_results"
    result_directory.mkdir(parents=True, exist_ok=True)
    result_name = "secret_test_result.json" if requested_test_file.name == "challenge_run_secret.py" else "public_test_result.json"
    result_path = result_directory / result_name
    temp_path: str | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=result_directory,
            prefix=".test-result-",
            suffix=".tmp",
            delete=False,
        ) as result_file:
            json.dump(structured, result_file, ensure_ascii=False, separators=(",", ":"))
            temp_path = result_file.name
        os.replace(temp_path, result_path)
        with result_path.open("r", encoding="utf-8") as result_file:
            structured = json.load(result_file)
        per_test = structured["per_test"]
        total = int(structured["total"])
        passed = int(structured["passed"])
    except (OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
        return {
            "passed": 0, "total": 0, "score": 0,
            "output": "Error: could not persist the server-owned test result.",
            "all_passed": False,
            "per_test": [],
        }
    finally:
        if temp_path and os.path.exists(temp_path):
            os.unlink(temp_path)

    all_passed = total > 0 and passed == total
    score = int((passed / total) * 80) if total > 0 else 0

    return {
        "passed": passed,
        "total": total,
        "score": score,
        "output": output.strip(),
        "all_passed": all_passed,
        "per_test": per_test,
    }


def run_tests(workspace_path: str) -> dict:
    """Run public tests from the server-private runner and return the safe result."""
    from architect.private_artifacts import private_workspace_dir

    public_runner = private_workspace_dir(workspace_path) / "challenge_run_public.py"
    return _run_test_file(workspace_path, str(public_runner))


def run_secret_tests(workspace_path: str) -> dict:
    """Run server-private secret tests used only for final submission scoring."""
    from architect.private_artifacts import private_workspace_dir

    secret_runner = private_workspace_dir(workspace_path) / "challenge_run_secret.py"
    return _run_test_file(workspace_path, str(secret_runner))


# ── Function extractor ────────────────────────────────────────────────────────

def _extract_all_funcs(code: str) -> dict[str, str]:
    """Return {func_name: source_lines} for every top-level or nested function."""
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return {}
    result = {}
    lines = code.splitlines()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            result[node.name] = "\n".join(lines[node.lineno - 1: node.end_lineno])
    return result


def _function_calls_from(code: str, function_names: set[str]) -> set[str]:
    """Return direct function names called from the selected functions."""
    if not function_names:
        return set()
    try:
        tree = ast.parse(code)
    except SyntaxError:
        return set()
    called: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name in function_names:
            for child in ast.walk(node):
                if isinstance(child, ast.Call) and isinstance(child.func, ast.Name):
                    called.add(child.func.id)
    return called


# ── Hint penalty ──────────────────────────────────────────────────────────────

def hint_penalty(hints_used: int) -> int:
    """Return the cumulative score deduction for the number of hints used."""
    return HINT_PENALTY[min(hints_used, len(HINT_PENALTY) - 1)]


# ── Location check ────────────────────────────────────────────────────────────

def check_fix_location(original_code: str, student_code: str, bug_func_name: str) -> bool:
    """
    Return True if the student's change touched the function that contains
    the bug (bug_func_name).  Used only for feedback; does not affect score.
    """
    if not bug_func_name:
        return True

    try:
        orig_tree = ast.parse(original_code)
        student_tree = ast.parse(student_code)
    except SyntaxError:
        return False

    def func_source(tree: ast.AST, name: str) -> str | None:
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == name:
                return ast.unparse(node)
        return None

    orig_func = func_source(orig_tree, bug_func_name)
    student_func = func_source(student_tree, bug_func_name)

    if orig_func is None or student_func is None:
        return True

    return orig_func != student_func


# ── LLM scorer ────────────────────────────────────────────────────────────────

_LLM_SYSTEM_PROMPT = """\
You are an expert code reviewer evaluating a student's fix for a programming challenge.

The student received a Python file with one or more deliberately injected bugs and was asked
to fix ALL of them with MINIMAL changes — ideally 1–3 lines per bug, without renaming
variables or restructuring logic.

You will be given:
1. Every bug function: the buggy version, the student's version, and the expected fix.
   Functions marked "NOT FIXED" were not touched by the student at all.
2. Test results BEFORE the student's change (run on the buggy code).
3. Test results AFTER the student's change (run on their submitted code).

Evaluate the submission on these criteria:
- Correctness  (0–50 pts): Do the tests pass after the fix? Is ALL the logic correct?
  Deduct heavily if the student left any bug unfixed (marked "NOT FIXED").
- Minimality   (0–30 pts): Did the student change only what was necessary?
    Inspect the complete patch line by line. Penalize unrelated added or modified code,
    including code added inside a function that also contains the fix. Functions listed under
    the separate deterministic scope penalty are already deducted after this LLM score; do not
    penalize those same functions twice. Extra rewrites lose points.
- Quality      (0–20 pts): Does the fix match the expected solution in intent and style?
  A fix that perfectly matches the expected approach scores 20.

If any bug function is marked "NOT FIXED", the Correctness score must be significantly
reduced (by at least 20 pts per unfixed bug) regardless of test results.

Respond ONLY with a valid JSON object — no markdown, no extra text:
{"score": <integer 0-100>, "explanation": "<2-4 sentence explanation>"}
"""


def llm_score_submission(
    changed_funcs: list[dict],
    test_before_passed: int,
    test_before_total: int,
    test_after_passed: int,
    test_after_total: int,
    test_output: str,
    per_test_before: list[dict] | None = None,
    per_test_after: list[dict] | None = None,
    submission_diff: str = "",
    unrelated_functions: list[str] | None = None,
    scope_penalty: int = 0,
    fallback_to_tests: bool = True,
) -> dict:
    """
    Ask the LLM to score the submission 0–100 and return an explanation.

    changed_funcs: list of {name, buggy, student, expected}
    Returns: {score: int, explanation: str}
    """
    # Build the function-by-function section
    func_sections = []
    for i, f in enumerate(changed_funcs, 1):
        if f.get("unfixed"):
            header = f"### Function {i}: `{f['name']}` — ⚠️ NOT FIXED BY STUDENT"
            student_label = "**Student's version (unchanged — bug still present):**"
        else:
            header = f"### Function {i}: `{f['name']}`"
            student_label = "**Student's fix:**"
        func_sections.append(
            f"{header}\n\n"
            f"**Buggy version (received by student):**\n```python\n{f['buggy']}\n```\n\n"
            f"{student_label}\n```python\n{f['student']}\n```\n\n"
            f"**Expected correct version:**\n```python\n{f['expected']}\n```"
        )

    funcs_text = "\n\n".join(func_sections) if func_sections else "(no function changes detected)"

    # Build per-test comparison table if we have both before and after breakdowns
    per_test_section = ""
    if per_test_before and per_test_after:
        before_map = {t["num"]: t["status"] for t in per_test_before}
        after_map  = {t["num"]: t["status"] for t in per_test_after}
        all_nums = sorted(set(before_map) | set(after_map))
        rows = []
        for n in all_nums:
            b = before_map.get(n, "—")
            a = after_map.get(n, "—")
            change = ""
            if b != a:
                change = f"  ← changed ({b} → {a})"
            rows.append(f"  Test {n:2d}: before={b:<5}  after={a}{change}")
        per_test_section = "\n\n## Per-Test Breakdown\n```\n" + "\n".join(rows) + "\n```"

    patch_section = (
        "## Complete Student Patch\n```diff\n" + redact_student_text(submission_diff)[:8000] + "\n```\n\n"
        if submission_diff else ""
    )
    scope_section = (
        f"## Separate deterministic scope penalty\n- Deduction: {scope_penalty} points\n"
        f"- Functions already covered by that deduction: {', '.join(unrelated_functions or []) or 'none'}\n\n"
    )
    human_text = (
        f"{scope_section}"
        f"{patch_section}"
        f"## Changed Functions\n\n{funcs_text}\n\n"
        f"## Test Results\n"
        f"- Before student's fix: {test_before_passed}/{test_before_total} tests passed\n"
        f"- After student's fix:  {test_after_passed}/{test_after_total} tests passed"
        f"{per_test_section}\n\n"
        f"## Test Output (after fix)\n```\n{redact_student_text(test_output)[:2000]}\n```"
    )

    try:
        llm = get_llm(temperature=0, request_timeout=60)
        response = llm.invoke([
            SystemMessage(content=_LLM_SYSTEM_PROMPT),
            HumanMessage(content=redact_student_text(human_text)),
        ])
        raw = response.content.strip()
        # Strip markdown code fences if the model wraps the JSON
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        data = json.loads(raw)
        score = max(0, min(100, int(data.get("score", 0))))
        explanation = str(data.get("explanation", ""))
        return {"score": score, "explanation": explanation}
    except Exception as exc:
        if not fallback_to_tests:
            return {
                "score": None,
                "explanation": f"Advisory review unavailable ({type(exc).__name__}).",
                "error": type(exc).__name__,
            }
        # Fallback: derive a simple score from test results so the UI never crashes
        if test_after_total > 0:
            ratio = test_after_passed / test_after_total
            fallback_score = int(ratio * 100)
        else:
            fallback_score = 0
        return {
            "score": fallback_score,
            "explanation": f"LLM scoring unavailable ({exc}). Score based on test results only.",
        }


# ── Baseline test runner (sabotaged code) ─────────────────────────────────────

def _run_tests_on_sabotaged(workspace_path: str, target_file: str, sabotaged_code: str) -> dict:
    """
    Temporarily write sabotaged_code to target_file, run both test files,
    then restore the original content.
    Returns {passed, total, per_test: [{num, status}]}.
    """
    target = Path(target_file)
    try:
        original_content = target.read_text(encoding="utf-8")
    except Exception:
        return {"passed": 0, "total": 0, "per_test": []}
    try:
        target.write_text(sabotaged_code, encoding="utf-8")
        pub = run_tests(workspace_path)
        sec = run_secret_tests(workspace_path)
        # Offset secret test numbers so they don't collide with public ones
        offset = pub["total"]
        sec_per = [{"num": t["num"] + offset, "status": t["status"]} for t in sec.get("per_test", [])]
        return {
            "passed":   pub["passed"] + sec["passed"],
            "total":    pub["total"]  + sec["total"],
            "per_test": pub.get("per_test", []) + sec_per,
        }
    except Exception:
        return {"passed": 0, "total": 0, "per_test": []}
    finally:
        try:
            target.write_text(original_content, encoding="utf-8")
        except Exception:
            pass


# ── Master evaluator ─────────────────────────────────────────────────────────

def evaluate_submission(
    workspace_path: str,
    student_code: str,
    original_code: str,
    bug_func_name: str,
    hints_used: int,
    sabotaged_code: str = "",
    target_file: str = "",
    bug_func_names: list | None = None,
    include_llm_review: bool = True,
) -> dict:
    """
    Full evaluation of a student submission.

    Runs public and secret tests, then optionally blends the LLM grade into the
    score at 10%. Without an LLM grade, the deterministic test score is used alone.

    Returns a dict with all score components and diagnostic fields:
        test_score        : int  (0-100, deterministic pass ratio)
        llm_score         : int  (0-100, advisory only)
        llm_explanation   : str  (LLM's advisory explanation)
      hint_penalty      : int  (0-30, subtracted)
      total_score       : int  (0-100, clamped to 0)
      passed            : int  (combined public + secret)
      total_tests       : int
      all_passed        : bool
      test_output       : str  (combined output)
      public_output     : str
      secret_output     : str
      correct_location  : bool  (informational only)
    """
    public_result = run_tests(workspace_path)
    secret_result = run_secret_tests(workspace_path)

    combined_passed = public_result["passed"] + secret_result["passed"]
    combined_total  = public_result["total"]  + secret_result["total"]
    all_passed      = combined_passed > 0 and combined_passed == combined_total

    combined_output = (
        "-- Public Tests --\n" + public_result["output"] + "\n\n"
        "-- Secret Tests --\n" + secret_result["output"]
    ).strip()
    # Identify which functions the student changed vs the sabotaged baseline
    ref_code = sabotaged_code if sabotaged_code else original_code
    ref_funcs = _extract_all_funcs(ref_code)
    stu_funcs = _extract_all_funcs(student_code)
    orig_funcs = _extract_all_funcs(original_code)

    common = set(ref_funcs) & set(stu_funcs)
    changed_funcs = []
    for name in sorted(common):
        if ref_funcs[name] != stu_funcs[name]:
            changed_funcs.append({
                "name":     name,
                "buggy":    ref_funcs[name],
                "student":  stu_funcs[name],
                "expected": orig_funcs.get(name, "(not found in original)"),
            })

    # For every expected bug function the student did NOT change, add it as
    # "unfixed" so the LLM sees the full picture and penalises accordingly.
    all_bug_names = bug_func_names or ([bug_func_name] if bug_func_name else [])
    changed_names = {f["name"] for f in changed_funcs}
    for fn in all_bug_names:
        if fn and fn not in changed_names:
            buggy_ver    = ref_funcs.get(fn, "")
            student_ver  = stu_funcs.get(fn, buggy_ver)
            expected_ver = orig_funcs.get(fn, "")
            if buggy_ver:
                changed_funcs.append({
                    "name":    fn,
                    "buggy":   buggy_ver,
                    "student": student_ver,
                    "expected": expected_ver or "(not found in original)",
                    "unfixed": True,
                })

    # If none of the injected bug functions were changed, the submission did not
    # attempt the actual fix and should receive no credit.
    bug_name_set = {fn for fn in all_bug_names if fn}
    touched_bug_function = bool(bug_name_set & changed_names)
    added_function_names = set(stu_funcs) - set(ref_funcs)
    called_helpers = _function_calls_from(student_code, bug_name_set)
    unrelated_functions = sorted(
        (changed_names | added_function_names) - bug_name_set - called_helpers
    )
    scope_penalty = min(
        MAX_UNRELATED_FUNCTION_PENALTY,
        len(unrelated_functions) * UNRELATED_FUNCTION_PENALTY,
    )
    submission_diff = "\n".join(difflib.unified_diff(
        ref_code.splitlines(), student_code.splitlines(),
        fromfile="received", tofile="student", lineterm="",
    ))

    # Collect per-test results for the "after" state (offset secret test numbers)
    offset = public_result["total"]
    sec_per_after = [{"num": t["num"] + offset, "status": t["status"]} for t in secret_result.get("per_test", [])]
    per_test_after = public_result.get("per_test", []) + sec_per_after

    # Run tests on the sabotaged baseline so we can report accurate before/after counts.
    if target_file and sabotaged_code:
        before_result   = _run_tests_on_sabotaged(workspace_path, target_file, sabotaged_code)
        before_passed   = before_result["passed"]
        before_total    = before_result["total"]
        per_test_before = before_result["per_test"]
    else:
        before_passed, before_total, per_test_before = 0, combined_total, []

    # LLM review contributes 10% when available; tests remain the primary score.
    if not include_llm_review:
        llm_result = {"score": None, "explanation": "Not requested."}
    elif all_bug_names and not touched_bug_function:
        llm_result = {
            "score": 0,
            "explanation": "No injected bug function was changed, so the submission receives no credit.",
        }
    else:
        llm_result = llm_score_submission(
            changed_funcs=changed_funcs,
            test_before_passed=before_passed,
            test_before_total=before_total,
            test_after_passed=combined_passed,
            test_after_total=combined_total,
            test_output=combined_output,
            per_test_before=per_test_before,
            per_test_after=per_test_after,
            submission_diff=submission_diff,
            unrelated_functions=unrelated_functions,
            scope_penalty=scope_penalty,
        )

    hint_deduction = hint_penalty(hints_used)
    test_score = _baseline_aware_test_score(
        per_test_before,
        per_test_after,
        combined_passed,
        combined_total,
    )
    total_penalty = hint_deduction + scope_penalty
    if all_bug_names and not touched_bug_function:
        grade_score = 0
    else:
        grade_score = combine_scores(
            test_score,
            llm_result["score"] if include_llm_review else None,
        )
    total = max(0, grade_score - total_penalty)
    correct_loc = check_fix_location(original_code, student_code, bug_func_name)

    return {
        "test_score":       test_score,
        "llm_score":        llm_result["score"],
        "llm_explanation":  llm_result["explanation"],
        "hint_penalty":     hint_deduction,
        "scope_penalty":    scope_penalty,
        "unrelated_functions": unrelated_functions,
        "total_penalty":    total_penalty,
        "total_score":      total,
        "passed":           combined_passed,
        "total_tests":      combined_total,
        "all_passed":       all_passed,
        "public_passed":    public_result["passed"],
        "public_total":     public_result["total"],
        "secret_passed":    secret_result["passed"],
        "secret_total":     secret_result["total"],
        "test_output":      combined_output,
        "public_output":    public_result["output"],
        "secret_output":    secret_result["output"],
        "correct_location": correct_loc,
        "per_test_before":  per_test_before,
        "per_test_after":   per_test_after,
        "before_passed":    before_passed,
        "before_total":     before_total,
        "changed_functions": [
            {
                "name": f["name"],
                "unfixed": bool(f.get("unfixed")),
            }
            for f in changed_funcs
        ],
        "changed_function_names": sorted(changed_names),
        "bug_function_names": all_bug_names,
        "touched_bug_function": touched_bug_function,
    }


def review_submission_record(record: dict) -> dict:
    """Produce an optional advisory review from an immutable submission snapshot."""
    challenge = record.get("challenge", {})
    submission = record.get("submission", {})
    tests = record.get("tests", {})
    original_code = str(challenge.get("original_code", ""))
    sabotaged_code = str(challenge.get("buggy_code", ""))
    student_code = str(submission.get("student_code", ""))
    ref_funcs = _extract_all_funcs(sabotaged_code or original_code)
    student_funcs = _extract_all_funcs(student_code)
    original_funcs = _extract_all_funcs(original_code)
    changed_names = {
        name for name in set(ref_funcs) & set(student_funcs)
        if ref_funcs[name] != student_funcs[name]
    }
    changed_funcs = [
        {
            "name": name,
            "buggy": ref_funcs[name],
            "student": student_funcs[name],
            "expected": original_funcs.get(name, "(not found in original)"),
        }
        for name in sorted(changed_names)
    ]
    bug_names = submission.get("bug_function_names") or challenge.get("bug_func_names") or []
    for name in bug_names:
        if name and name not in changed_names and name in ref_funcs:
            changed_funcs.append({
                "name": name,
                "buggy": ref_funcs[name],
                "student": student_funcs.get(name, ref_funcs[name]),
                "expected": original_funcs.get(name, "(not found in original)"),
                "unfixed": True,
            })

    if bug_names and not changed_names.intersection(bug_names):
        return {
            "score": 0,
            "explanation": "No injected bug function was changed, so the submission receives no credit.",
        }
    return llm_score_submission(
        changed_funcs=changed_funcs,
        test_before_passed=int(tests.get("before_passed", 0)),
        test_before_total=int(tests.get("before_total", 0)),
        test_after_passed=int(tests.get("passed_tests", 0)),
        test_after_total=int(tests.get("total_tests", 0)),
        test_output=str(tests.get("test_output", "")),
        per_test_before=tests.get("per_test_before", []),
        per_test_after=tests.get("per_test_after", []),
        submission_diff=str(submission.get("student_diff", "")),
        unrelated_functions=list((record.get("scoring") or {}).get("unrelated_functions", [])),
        scope_penalty=int((record.get("scoring") or {}).get("scope_penalty", 0)),
        fallback_to_tests=False,
    )
