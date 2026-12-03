import os
import py_compile
import stat
import subprocess
import tempfile
import io
import json
from pathlib import Path
from unittest.mock import patch

from architect.challenge_deployer import deploy_challenge
from concurrent.futures import ThreadPoolExecutor
from architect.private_artifacts import ensure_private_workspace_dir, private_workspace_dir
from architect import repo_cloner
from architect.saboteur import _try_exec
from orchestrator.scoring import (
    _MAX_TEST_OUTPUT_BYTES,
    _capture_test_output,
    _run_test_file,
    run_secret_tests,
)
import llm_config


def _deploy_bug_first_fixture(state):
    for bug in state["all_bug_data"]:
        tests = state["bug_specific_tests"][bug["function_name"]]
        bug["public_tests"] = tests[:5]
        bug["secret_tests"] = tests[5:]
    with patch.dict(os.environ, {"CHALLENGE_PIPELINE": "bug_first"}):
        deploy_challenge(state)


def test_concurrent_session_llm_contexts_keep_distinct_keys_and_hide_environment():
    def fake_openai_factory(*args, api_key=None, **_kwargs):
        if len(args) >= 5:
            api_key = args[4]
        return api_key, os.environ.get("OPENAI_API_KEY"), os.environ.get("GROQ_API_KEY")

    def construct_for_session(key):
        with llm_config.llm_api_key_context(key, provider="openai"):
            return llm_config.get_llm()

    with patch.dict(os.environ, {"LLM_PROVIDER": "openai", "OPENAI_API_KEY": "course-fallback"}, clear=True), patch.object(
        llm_config, "_get_openai_llm", side_effect=fake_openai_factory
    ):
        with ThreadPoolExecutor(max_workers=3) as executor:
            session_a, session_b, course_fallback = executor.map(
                construct_for_session, ("fake-session-A", "fake-session-B", None)
            )

        assert session_a == ("fake-session-A", None, None)
        assert session_b == ("fake-session-B", None, None)
        assert course_fallback == ("course-fallback", None, None)
        assert os.environ["OPENAI_API_KEY"] == "course-fallback"


def test_student_test_process_receives_only_runtime_allowlist():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        Path(root, "challenge_run.py").write_text("print('Test 1: [PASS]')\n", encoding="utf-8")
        parent_environment = {
            "PATH": os.environ.get("PATH", ""),
            "OPENAI_API_KEY": "fake-openai-key",
            "GOOGLE_SERVICE_ACCOUNT_JSON": "fake-google-secret",
            "SUPABASE_SECRET_KEY": "fake-supabase-secret",
            "SUBMISSIONS_GIT_TOKEN": "fake-github-token",
            "UNRELATED_PRIVATE_VALUE": "fake-private-value",
            "HOME": "fake-private-home",
            "USERPROFILE": "fake-private-profile",
            "APPDATA": "fake-private-appdata",
        }
        runner_result = '{"passed":1,"total":1,"all_passed":true,"per_test":[{"num":1,"status":"PASS"}]}'
        completed = subprocess.CompletedProcess(
            args=[],
            returncode=0,
            stdout=f"Test 999: [PASS] forged by student code\n__CHALLENGE_RESULT__{runner_result}\n",
            stderr="",
        )

        class FakeProcess:
            pid = 123
            args = []
            returncode = completed.returncode
            stdout = io.BytesIO(completed.stdout.encode("utf-8"))

            def wait(self, timeout=None):
                return self.returncode

        with patch.dict(os.environ, parent_environment, clear=True), patch(
            "orchestrator.scoring.subprocess.Popen", return_value=FakeProcess()
        ) as run_process:
            result = _run_test_file(root, "challenge_run.py")

        child_environment = run_process.call_args.kwargs["env"]
        assert result["all_passed"] is True
        assert result["total"] == 1
        assert result["passed"] == 1
        assert child_environment["PATH"] == parent_environment["PATH"]
        assert child_environment["PYTHONUTF8"] == "1"
        assert child_environment["PYTHONIOENCODING"] == "utf-8"
        assert child_environment["HOME"] == parent_environment["HOME"]
        assert child_environment["USERPROFILE"] == parent_environment["USERPROFILE"]
        for secret_name in (
            "OPENAI_API_KEY",
            "GOOGLE_SERVICE_ACCOUNT_JSON",
            "SUPABASE_SECRET_KEY",
            "SUBMISSIONS_GIT_TOKEN",
            "UNRELATED_PRIVATE_VALUE",
            "APPDATA",
        ):
            assert secret_name not in child_environment


def test_home_expansion_uses_runtime_profile_without_exposing_credentials():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "attempt-home-expansion"
        workspace.mkdir()
        home = str(Path(root) / "student-home")
        expected = home + "/projects/$USER"
        runner = workspace / "challenge_run.py"
        runner.write_text(
            "import json\nimport os\n"
            f"ok = os.path.expanduser('~/projects/$USER') == {expected!r}\n"
            "ok = ok and 'OPENAI_API_KEY' not in os.environ and 'SUPABASE_SECRET_KEY' not in os.environ\n"
            "print('__CHALLENGE_RESULT__' + json.dumps({'passed': int(ok), 'total': 1, "
            "'per_test': [{'num': 1, 'status': 'PASS' if ok else 'FAIL'}]}))\n",
            encoding="utf-8",
        )
        with patch.dict(os.environ, {
            "HOME": home, "USERPROFILE": home,
            "OPENAI_API_KEY": "fake-provider-key", "SUPABASE_SECRET_KEY": "fake-cloud-key",
        }):
            result = _run_test_file(str(workspace), str(runner))
        assert result["all_passed"], result["output"]


def test_test_runner_missing_structured_result_fails_closed():
    with tempfile.TemporaryDirectory() as root:
        Path(root, "challenge_run.py").write_text("print('Test 1: [PASS]')\n", encoding="utf-8")
        class FakeProcess:
            pid = 123
            args = []
            returncode = 0
            stdout = io.BytesIO(b"Test 1: [PASS]\nTest 2: [PASS]\n")

            def wait(self, timeout=None):
                return self.returncode

        with patch("orchestrator.scoring.subprocess.Popen", return_value=FakeProcess()):
            result = _run_test_file(root, "challenge_run.py")

    assert result["passed"] == 0
    assert result["total"] == 0
    assert result["all_passed"] is False


def test_test_runner_timeout_terminates_process_tree():
    with tempfile.TemporaryDirectory() as root:
        Path(root, "challenge_run.py").write_text("pass\n", encoding="utf-8")

        class FakeProcess:
            pid = 123
            args = []
            stdout = io.BytesIO()

            def __init__(self):
                self.wait_calls = 0
                self.returncode = None

            def wait(self, timeout=None):
                self.wait_calls += 1
                if self.wait_calls == 1:
                    raise subprocess.TimeoutExpired("challenge_run.py", timeout)
                self.returncode = -9
                return self.returncode

        process = FakeProcess()
        with patch("orchestrator.scoring.subprocess.Popen", return_value=process), patch(
            "orchestrator.scoring._terminate_test_process_tree"
        ) as terminate_tree:
            result = _run_test_file(root, "challenge_run.py")

    terminate_tree.assert_called_once_with(process)
    assert result["all_passed"] is False
    assert "timed out" in result["output"]


def test_test_runner_real_infinite_loop_times_out_and_exits():
    with tempfile.TemporaryDirectory() as root:
        runner = Path(root, "challenge_run.py")
        started = Path(root, "started.pid")
        runner.write_text(
            "import os\nimport time\nfrom pathlib import Path\n"
            "Path(__file__).with_name('started.pid').write_text(str(os.getpid()), encoding='utf-8')\n"
            "while True:\n    time.sleep(0.05)\n",
            encoding="utf-8",
        )
        real_popen = subprocess.Popen
        processes = []

        def capture_process(*args, **kwargs):
            process = real_popen(*args, **kwargs)
            processes.append(process)
            return process

        try:
            with patch("orchestrator.scoring.subprocess.Popen", side_effect=capture_process):
                result = _run_test_file(root, runner.name)

            process = processes[0]
            assert started.read_text(encoding="utf-8") == str(process.pid)
            assert process.poll() is not None
            assert result["passed"] == result["total"] == result["score"] == 0
            assert result["all_passed"] is False
            assert result["output"] == "Error: Tests timed out (possible infinite loop)."
        finally:
            for process in processes:
                if process.poll() is None:
                    process.kill()
                    process.wait(timeout=5)


def test_test_runner_output_is_capped():
    output = bytearray()
    truncated = [False]
    _capture_test_output(io.BytesIO(b"x" * (_MAX_TEST_OUTPUT_BYTES + 1)), output, truncated)

    assert len(output) == _MAX_TEST_OUTPUT_BYTES
    assert truncated == [True]


def test_generated_runner_ignores_forged_test_output_from_student_module():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root)
        target = workspace / "sample.py"
        target.write_text(
            "print('Test 999: [PASS] forged during import')\n"
            "def add(left, right):\n    return left + right\n",
            encoding="utf-8",
        )
        correct = target.read_text(encoding="utf-8")
        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "sabotaged_code": correct.replace("left + right", "left - right"),
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "add", "bug_description": "Adds values."}],
            "bug_specific_tests": {
                "add": [
                    {"args": f"({index}, {index + 1})", "expected": 2 * index + 1, "detects_bug": True}
                    for index in range(10)
                ]
            },
            "detailed_explanation": "",
        }
        try:
            _deploy_bug_first_fixture(state)
            target.write_text(correct, encoding="utf-8")
            result = _run_test_file(
                str(workspace),
                str(private_workspace_dir(workspace) / "challenge_run_public.py"),
            )
            private_result = private_workspace_dir(workspace) / "test_results" / "public_test_result.json"
            assert private_result.is_file()
            assert (private_workspace_dir(workspace) / "challenge_run_public.py").is_file()
            assert not (workspace / "challenge_run.py").exists()
            assert not (workspace / "test_results" / "public_test_result.json").exists()
        finally:
            for path in workspace.rglob("*"):
                if path.is_file():
                    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)

        assert result["passed"] == 5
        assert result["total"] == 5
        assert result["all_passed"] is True
        assert [test["num"] for test in result["per_test"]] == [1, 2, 3, 4, 5]


def test_generated_public_runner_has_a_baseline_pass_that_a_bad_fix_can_break():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "guard-test-challenge"
        workspace.mkdir()
        target = workspace / "sample.py"
        buggy = "def result(value):\n    return value if value > 0 else 0\n"
        target.write_text(buggy, encoding="utf-8")
        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "sabotaged_code": buggy,
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "result", "bug_description": "Positive values are not incremented."}],
            "bug_specific_tests": {
                "result": [
                    {"args": f"({value},)", "expected": repr(value + 1 if value > 0 else 0),
                     "expected_is_repr": True, "detects_bug": value > 0}
                    for value in (1, 2, 3, -2, -3, 4, 5, 6, -4, -5)
                ],
            },
            "detailed_explanation": "",
        }
        _deploy_bug_first_fixture(state)
        runner = str(private_workspace_dir(workspace) / "challenge_run_public.py")

        baseline = _run_test_file(str(workspace), runner)
        secret_runner = str(private_workspace_dir(workspace) / "challenge_run_secret.py")
        baseline_secret = _run_test_file(str(workspace), secret_runner)
        assert baseline["passed"] == 2, baseline
        assert baseline["total"] == 5
        assert [test["status"] for test in baseline["per_test"]] == ["FAIL", "FAIL", "FAIL", "PASS", "PASS"]
        assert baseline_secret["passed"] == 2, baseline_secret
        assert baseline_secret["total"] == 5
        assert [test["status"] for test in baseline_secret["per_test"]] == ["FAIL", "FAIL", "FAIL", "PASS", "PASS"]

        target.write_text("def result(value):\n    return value + 1\n", encoding="utf-8")
        partial_fix = _run_test_file(str(workspace), runner)
        partial_fix_secret = _run_test_file(str(workspace), secret_runner)

    assert partial_fix["passed"] == 3
    assert partial_fix["total"] == 5
    assert [test["status"] for test in partial_fix["per_test"]] == ["PASS", "PASS", "PASS", "FAIL", "FAIL"]
    assert partial_fix_secret["passed"] == 3
    assert partial_fix_secret["total"] == 5
    assert [test["status"] for test in partial_fix_secret["per_test"]] == ["PASS", "PASS", "PASS", "FAIL", "FAIL"]


def test_runtime_profile_tests_ignore_volatile_values_keep_format_check_and_bound_diffs():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "profile-challenge"
        workspace.mkdir()
        target = workspace / "sample.py"
        profile = {
            "_eco_version": "1.1.0",
            "cwd": "a different source working directory",
            "guid": "generated-guid",
            "time_utc": "generated-time",
            "username": "source-user",
            "python": {"argv": "source-server-command"},
        }
        expected_cases = [
            (indent, index, json.dumps(profile, sort_keys=True, indent=2 if indent else None))
            for index, indent in enumerate((True, True, True, False, False, True, True, True, False, False))
        ]
        tests = [
            {"args": repr((indent, index)), "expected": repr(expected), "expected_is_repr": True,
             "detects_bug": indent}
            for indent, index, expected in expected_cases
        ]

        def execute(indent_expression):
            correct = (
                "import json, os, sys, time, uuid\n"
                "def get_profile_json(indent=False, case=None):\n"
                "    profile = {'_eco_version': '1.1.0', 'cwd': os.getcwd(), "
                "'guid': uuid.uuid4().hex, 'time_utc': str(time.time()), "
                "'username': os.getenv('USER', ''), 'python': {'argv': sys.argv[0]}}\n"
                f"    return json.dumps(profile, sort_keys=True, indent={indent_expression})\n"
            )
            _deploy_bug_first_fixture({
                "clone_path": str(workspace),
                "target_file": str(target),
                "sabotaged_code": correct.replace(indent_expression, "3 if indent else None"),
                "sabotaged_files": {},
                "all_bug_data": [{"function_name": "get_profile_json", "bug_description": "Profile formatting."}],
                "bug_specific_tests": {"get_profile_json": tests},
                "detailed_explanation": "",
            })
            target.write_text(correct, encoding="utf-8")
            return _run_test_file(
                str(workspace), str(private_workspace_dir(workspace) / "challenge_run_public.py")
            )

        correct = execute("2 if indent else None")
        wrong_indent = execute("3 if indent else None")

    assert correct["passed"] == 5, correct["output"]
    assert correct["all_passed"] is True
    assert wrong_indent["passed"] == 2, wrong_indent["output"]
    assert wrong_indent["all_passed"] is False
    detail_lines = [line for line in wrong_indent["output"].splitlines() if "expected =" in line or "got      =" in line]
    assert len(detail_lines) == 6, wrong_indent["output"]
    assert all(len(line) < 190 for line in detail_lines)
    assert all("JSON profile indent=2; data matches" in line for line in detail_lines[::2])
    assert all("JSON profile indent=3; data matches" in line for line in detail_lines[1::2])


def test_legacy_profile_runner_migrates_value_comparison_and_prints_short_diff():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "legacy-profile-challenge"
        workspace.mkdir()
        target = workspace / "sample.py"
        target.write_text(
            "import json, os, time, uuid\n"
            "def get_profile_json(indent=False):\n"
            "    profile = {'_eco_version': '1.1.0', 'cwd': os.getcwd(), "
            "'guid': uuid.uuid4().hex, 'time_utc': str(time.time()), 'python': {'argv': 'runtime'}}\n"
            "    return json.dumps(profile, sort_keys=True, indent=3 if indent else None)\n",
            encoding="utf-8",
        )
        snapshot = {
            "_eco_version": "1.1.0", "cwd": "source directory", "guid": "old-guid",
            "time_utc": "old-time", "python": {"argv": "server command"},
        }
        cases = repr((False,)), json.dumps(snapshot, sort_keys=True)
        pretty_case = repr((True,)), json.dumps(snapshot, sort_keys=True, indent=2)
        runner = (
            "import sys\nimport json\nimport re\n"
            "_RUNTIME_ADDRESS_RE = re.compile(r'(?<= at )0x[0-9a-fA-F]+(?=>)')\n"
            "def _normalize_runtime_repr(value):\n"
            "    return _RUNTIME_ADDRESS_RE.sub('0x<address>', value)\n"
            f"sys.path.insert(0, {str(workspace)!r})\n"
            "from sample import get_profile_json\n"
            f"_BUG1_TESTS = [({cases[0]}, {cases[1]!r}, 'value'), ({pretty_case[0]}, {pretty_case[1]!r}, 'value')]\n"
            "def test_bug1():\n"
            "    passed = crashed = 0\n    statuses = []\n"
            "    for j, (args, expected, comparison_mode) in enumerate(_BUG1_TESTS, 1):\n"
            "        try:\n            result = get_profile_json(*args)\n"
            "            actual = _normalize_runtime_repr(repr(result)) if comparison_mode == 'repr' else result\n"
            "            ok = actual == expected\n            status = 'PASS' if ok else 'FAIL'\n"
            "            passed += ok\n            statuses.append(status)\n"
                "            print(f'  Test {j}: {status}')\n"
            "            if not ok:\n"
                "                print(f'           args     = {args!r}')\n"
            "                print(f'           expected = {expected}')\n"
            "                print(f'           got      = {result}')\n"
            "        except Exception as exc:\n            crashed += 1\n            statuses.append('CRASH')\n"
            "    return passed, crashed, statuses\n"
            "def run_all_tests():\n"
            "    passed, crashed, statuses = test_bug1()\n    total = len(_BUG1_TESTS)\n"
            "    per_test = [{'num': i + 1, 'status': status} for i, status in enumerate(statuses)]\n"
            "    print('__CHALLENGE_RESULT__' + json.dumps({'passed': passed, 'total': total, 'per_test': per_test}))\n"
            "if __name__ == '__main__': run_all_tests()\n"
        )
        private = ensure_private_workspace_dir(workspace)
        (private / "challenge_run_public.py").write_text(runner, encoding="utf-8")
        result = _run_test_file(str(workspace), str(private / "challenge_run_public.py"))

    assert result["passed"] == 1, result["output"]
    assert result["total"] == 2
    detail_lines = [line for line in result["output"].splitlines() if "expected =" in line or "got      =" in line]
    assert len(detail_lines) == 2, result["output"]
    assert all(len(line) < 190 for line in detail_lines)
    assert "JSON profile indent=2; data matches" in detail_lines[0]
    assert "JSON profile indent=3; data matches" in detail_lines[1]


def test_generated_runners_execute_same_size_same_mtime_edit_not_existing_bytecode():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "attempt-bytecode"
        workspace.mkdir()
        target = workspace / "sample.py"
        buggy = "def answer(value): return value + 0\n"
        fixed = "def answer(value): return value + 1\n"
        target.write_text(buggy, encoding="utf-8")
        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "original_code": fixed,
            "sabotaged_code": buggy,
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "answer", "bug_description": "Add one."}],
            "bug_specific_tests": {
                "answer": [{"args": f"({value},)", "expected": value + 1, "detects_bug": True}
                           for value in range(10)]
            },
        }
        try:
            _deploy_bug_first_fixture(state)
            original_stat = target.stat()
            cache = Path(py_compile.compile(
                str(target), doraise=True, invalidation_mode=py_compile.PycInvalidationMode.TIMESTAMP
            ))
            assert cache.is_file()
            cached_bytes = cache.read_bytes()
            private = private_workspace_dir(workspace)
            runners = {"challenge_run_public.py": 5, "challenge_run_secret.py": 5}
            for name, total in runners.items():
                baseline = _run_test_file(str(workspace), str(private / name))
                assert baseline["total"] == total, baseline
                assert baseline["passed"] == 0, baseline
                assert all(test["status"] == "FAIL" for test in baseline["per_test"]), baseline

            target.write_text(fixed, encoding="utf-8")
            os.utime(target, ns=(original_stat.st_atime_ns, original_stat.st_mtime_ns))
            assert target.stat().st_size == original_stat.st_size
            assert target.stat().st_mtime_ns == original_stat.st_mtime_ns
            assert cache.read_bytes() == cached_bytes
            results = {
                name: _run_test_file(str(workspace), str(private / name)) for name in runners
            }
            assert all(result["total"] == runners[name] for name, result in results.items()), results
            assert all(result["passed"] == runners[name] for name, result in results.items()), results
            assert all(result["all_passed"] for result in results.values()), results
            assert all(test["status"] == "PASS" for result in results.values()
                       for test in result["per_test"]), results
        finally:
            for path in Path(root).rglob("*"):
                if path.is_file():
                    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)


def test_generated_runner_compares_runtime_object_reprs_without_addresses():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / str(__import__("uuid").uuid4())
        workspace.mkdir()
        target = workspace / "sample.py"
        correct = "def marker(case=None):\n    return object()\n"
        target.write_text(correct, encoding="utf-8")
        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "original_code": target.read_text(encoding="utf-8"),
            "sabotaged_code": "def marker(case=None):\n    return None\n",
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "marker", "bug_description": "Return a marker."}],
            "bug_specific_tests": {
                "marker": [{"args": repr((index,)), "expected": repr(object()),
                            "expected_is_repr": True, "detects_bug": True} for index in range(10)]
            },
        }
        try:
            _deploy_bug_first_fixture(state)
            target.write_text(correct, encoding="utf-8")
            result = _run_test_file(
                str(workspace),
                str(private_workspace_dir(workspace) / "challenge_run_public.py"),
            )
        finally:
            for path in workspace.rglob("*"):
                if path.is_file():
                    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)

        assert result["passed"] == result["total"] == 5, result
        assert result["all_passed"] is True


def test_legacy_generated_runner_matches_fallback_object_to_named_sentinel():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "attempt-legacy"
        workspace.mkdir()
        (workspace / "sample.py").write_text(
            "class Sentinel:\n"
            "    def __repr__(self): return '_KWARG_MARK'\n"
            "def marker(): return Sentinel()\n",
            encoding="utf-8",
        )
        private_dir = private_workspace_dir(workspace)
        private_dir.mkdir(parents=True)
        expected = repr(object())
        runner = private_dir / "challenge_run_public.py"
        runner.write_text(
            "import json\n"
            "import sys\n"
            f"sys.path.insert(0, {str(workspace)!r})\n"
            "from sample import marker\n"
            f"expected = {expected!r}\n"
            "def run_all_tests():\n"
            "    result = marker()\n"
            "    ok = result == expected\n"
            "    status = 'PASS' if ok else 'FAIL'\n"
            "    print('__CHALLENGE_RESULT__' + json.dumps({'passed': int(ok), 'total': 1, 'per_test': [{'num': 1, 'status': status}]}))\n"
            "if __name__ == '__main__':\n"
            "    run_all_tests()\n",
            encoding="utf-8",
        )

        result = _run_test_file(str(workspace), str(runner))

        assert result["passed"] == 1, result
        assert result["all_passed"] is True
        assert "comparison_mode" not in runner.read_text(encoding="utf-8")
        assert "_legacy_result_matches" in runner.read_text(encoding="utf-8")


def test_generated_runner_matches_relative_import_sentinel_repr():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "attempt-sentinel"
        package = workspace / "samplepkg"
        package.mkdir(parents=True)
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "typeutils.py").write_text(
            "def make_sentinel(name):\n"
            "    class Sentinel:\n"
            "        def __repr__(self): return name\n"
            "    return Sentinel()\n",
            encoding="utf-8",
        )
        target = package / "cacheutils.py"
        source = (
            "try:\n"
            "    from .typeutils import make_sentinel\n"
            "    _KWARG_MARK = make_sentinel('_KWARG_MARK')\n"
            "except ImportError:\n"
            "    _KWARG_MARK = object()\n"
            "def make_key(case=None):\n"
            "    return {'marker': _KWARG_MARK}\n"
        )
        target.write_text(source, encoding="utf-8")
        success, expected_repr = _try_exec(source, "make_key", "()", str(target))
        assert success and expected_repr == "{'marker': _KWARG_MARK}"

        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "original_code": source,
            "sabotaged_code": source.replace("return {'marker': _KWARG_MARK}", "return None"),
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "make_key", "bug_description": "Stable sentinel case."}],
            "bug_specific_tests": {
                "make_key": [{"args": repr((index,)), "expected": expected_repr,
                              "expected_is_repr": True, "detects_bug": True} for index in range(10)]
            },
        }
        try:
            _deploy_bug_first_fixture(state)
            target.write_text(source, encoding="utf-8")
            result = _run_test_file(
                str(workspace),
                str(private_workspace_dir(workspace) / "challenge_run_public.py"),
            )
        finally:
            for path in workspace.rglob("*"):
                if path.is_file():
                    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)

        assert result["passed"] == result["total"] == 5
        assert result["all_passed"] is True


def test_secret_runner_and_cases_live_outside_student_workspace():
    with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
        workspace = Path(root) / "attempt-1"
        workspace.mkdir()
        target = workspace / "sample.py"
        target.write_text(
            "def add(left, right):\n    return left + right\n",
            encoding="utf-8",
        )
        correct = target.read_text(encoding="utf-8")
        state = {
            "clone_path": str(workspace),
            "target_file": str(target),
            "sabotaged_code": correct.replace("left + right", "left - right"),
            "sabotaged_files": {},
            "all_bug_data": [{"function_name": "add", "bug_description": "Adds values."}],
            "bug_specific_tests": {
                "add": [
                    {"args": f"({index}, {index + 1})", "expected": 2 * index + 1, "detects_bug": True}
                    for index in range(10)
                ]
            },
            "detailed_explanation": "",
        }
        try:
            _deploy_bug_first_fixture(state)
            target.write_text(correct, encoding="utf-8")
            private_dir = private_workspace_dir(workspace)
            assert not (workspace / "challenge_run_secret.py").exists()
            assert not (workspace / ".metadata" / "challenge_run_secret.py").exists()
            assert (private_dir / "challenge_run_secret.py").is_file()
            assert (private_dir / "secret_tests.json").is_file()

            result = run_secret_tests(str(workspace))
            private_result = private_dir / "test_results" / "secret_test_result.json"
            assert private_result.is_file()
            assert not (workspace / "test_results" / "secret_test_result.json").exists()
            assert result["passed"] == 5
            assert result["total"] == 5
            assert result["all_passed"] is True
        finally:
            for path in workspace.rglob("*"):
                if path.is_file():
                    path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)
            private_dir = private_workspace_dir(workspace)
            if private_dir.exists():
                for path in private_dir.rglob("*"):
                    if path.is_file():
                        path.chmod(stat.S_IRUSR | stat.S_IWUSR | stat.S_IRGRP | stat.S_IROTH)