import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

from architect import repo_cloner
from architect.private_artifacts import ensure_private_workspace_dir, private_workspace_dir
import supabase_generation_prompts
from challenge_runtime import (
    ChallengeWorkspace,
    create_challenge,
    create_challenge_from_round,
    create_challenge_round_archive,
    create_challenge_round,
    delete_challenge_round,
)


class FakeArchitectGraph:
    def invoke(self, state):
        self.input_state = state
        workspace = Path(state["clone_path"])
        workspace.mkdir(parents=True)
        target = workspace / "sample.py"
        target.write_text("def broken(): return None\n", encoding="utf-8")
        return {
            "clone_path": str(workspace),
            "target_file": str(target),
            "original_code": "def broken(): return 1\n",
            "sabotaged_code": "def broken(): return None\n",
            "public_tests": [{"args": "()", "expected": "1"}],
            "secret_tests": [{"args": "()", "expected": "1"}],
        }


class ChallengeRuntimeTests(unittest.TestCase):
    def test_create_challenge_uses_unique_workspace_and_writes_state(self):
        with tempfile.TemporaryDirectory() as root:
            workspace_id = str(uuid4())
            graph = FakeArchitectGraph()
            with patch.object(repo_cloner, "WORKSPACES_DIR", root), patch(
                "architect.graph.build_graph", return_value=graph
            ), patch.object(
                supabase_generation_prompts,
                "load_generation_prompt_supplements",
                return_value={"test_generation": {"revision": 4, "instructions": "Prefer edge cases."}},
            ):
                workspace_path = Path(create_challenge(
                    "https://github.com/acme/demo",
                    nesting_level=2,
                    num_bugs=1,
                    workspace_id=workspace_id,
                    generation_id="job-123",
                ))

            self.assertEqual(graph.input_state["generation_id"], "job-123")
            self.assertEqual(graph.input_state["prompt_supplements"]["test_generation"]["revision"], 4)
            self.assertEqual(workspace_path.parent, Path(root))
            self.assertTrue((workspace_path / "challenge_state.json").is_file())
            state = json.loads((workspace_path / "challenge_state.json").read_text(encoding="utf-8"))
            self.assertEqual(state["target_file"], "sample.py")
            self.assertEqual(state["sabotaged_code"], "def broken(): return None\n")
            self.assertNotIn("original_code", state)
            self.assertNotIn("public_tests", state)
            with patch.object(repo_cloner, "WORKSPACES_DIR", root):
                private_state = json.loads((private_workspace_dir(workspace_path) / "challenge_state.json").read_text(encoding="utf-8"))
            self.assertEqual(private_state["target_file"], "sample.py")
            self.assertEqual(private_state["original_code"], "def broken(): return 1\n")
            self.assertEqual(private_state["public_tests"], [{"args": "()", "expected": "1"}])
            with patch.object(repo_cloner, "WORKSPACES_DIR", root):
                workspace = ChallengeWorkspace(str(workspace_path))
            self.assertEqual(workspace.target_file, "sample.py")

    def test_round_creates_identical_isolated_workspaces_and_verifies_hashes(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            source = Path(root) / str(uuid4())
            source.mkdir()
            (source / "sample.py").write_text("def broken(): return None\n", encoding="utf-8")
            (source / "STUDENT_README.md").write_text("Fix the behavior.\n", encoding="utf-8")
            (source / "challenge_state.json").write_text(json.dumps({
                "github_url": "https://github.com/acme/demo",
                "workspace_path": str(source),
                "target_file": "sample.py",
                "original_code": "def broken(): return 1\n",
                "sabotaged_code": "def broken(): return None\n",
                "original_bug_func_source": "def broken(): return 1\n",
            }), encoding="utf-8")
            (source / "detailed_explanation.txt").write_text("Private solution", encoding="utf-8")
            source_private = ensure_private_workspace_dir(source)
            (source_private / "challenge_run_public.py").write_text("public runner\n", encoding="utf-8")
            (source_private / "challenge_run_secret.py").write_text("secret runner\n", encoding="utf-8")
            (source_private / "secret_tests.json").write_text('{"secret_tests": []}', encoding="utf-8")
            (source / "sample.py").write_text("def broken(): return 1\n", encoding="utf-8")

            round_info = create_challenge_round(source, timer_minutes=30)
            first_path, first_round = create_challenge_from_round(round_info["round_id"], str(uuid4()))
            second_path, second_round = create_challenge_from_round(round_info["round_id"], str(uuid4()))
            first_workspace = ChallengeWorkspace(first_path)
            second_workspace = ChallengeWorkspace(second_path)

            visible_state = json.loads((Path(first_path) / "challenge_state.json").read_text(encoding="utf-8"))
            self.assertNotIn("original_code", visible_state)
            self.assertNotIn("original_bug_func_source", visible_state)
            self.assertFalse((Path(first_path) / "detailed_explanation.txt").exists())
            self.assertEqual(first_workspace.original_code, "def broken(): return 1\n")
            self.assertEqual((source / "sample.py").read_text(encoding="utf-8"), "def broken(): return 1\n")
            self.assertEqual(first_workspace.read_file("sample.py"), "def broken(): return None\n")

            self.assertEqual(first_round["artifact_hash"], second_round["artifact_hash"])
            self.assertEqual(first_round["tests_hash"], second_round["tests_hash"])
            self.assertEqual(first_workspace.read_file("sample.py"), second_workspace.read_file("sample.py"))
            self.assertEqual(first_workspace.secret_tests, second_workspace.secret_tests)
            self.assertEqual(first_round["timer_minutes"], 30)
            self.assertNotEqual(first_workspace.workspace, second_workspace.workspace)

            first_workspace.write_file("sample.py", "def broken(): return 1\n")
            self.assertNotEqual(first_workspace.read_file("sample.py"), second_workspace.read_file("sample.py"))
            self.assertEqual((Path(root) / ".rounds" / round_info["round_id"] / "workspace" / "sample.py").read_text(encoding="utf-8"), "def broken(): return None\n")

            for path in Path(root).rglob("*"):
                if path.is_file():
                    path.chmod(0o600)

    def test_round_runner_tests_edited_student_workspace_not_source(self):
        from orchestrator.scoring import run_tests, run_secret_tests

        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            source = Path(root) / str(uuid4())
            source.mkdir()
            buggy = "def result(): return 0\n"
            (source / "sample.py").write_text(buggy, encoding="utf-8")
            (source / "challenge_state.json").write_text(json.dumps({
                "target_file": "sample.py",
                "sabotaged_code": buggy,
            }), encoding="utf-8")
            runner = (
                "import sys\nimport json\n"
                f"sys.path.insert(0, {str(source)!r})\n"
                "from sample import result\n"
                "ok = result() == 1\n"
                "status = 'PASS' if ok else 'FAIL'\n"
                "print('__CHALLENGE_RESULT__' + json.dumps({'passed': int(ok), 'total': 1, "
                "'per_test': [{'num': 1, 'status': status}]}))\n"
            )
            private = ensure_private_workspace_dir(source)
            for name in ("challenge_run_public.py", "challenge_run_secret.py"):
                (private / name).write_text(runner, encoding="utf-8")
            (private / "secret_tests.json").write_text('{"secret_tests": []}', encoding="utf-8")
            manifest = create_challenge_round(source)
            workspace_path, _ = create_challenge_from_round(manifest["round_id"], str(uuid4()))
            workspace = ChallengeWorkspace(workspace_path)

            self.assertEqual(run_tests(str(workspace.workspace))["passed"], 0)
            workspace.write_file("sample.py", "def result(): return 1\n")
            self.assertEqual(run_tests(str(workspace.workspace))["passed"], 1)
            self.assertEqual(run_secret_tests(str(workspace.workspace))["passed"], 1)
            self.assertEqual((source / "sample.py").read_text(encoding="utf-8"), buggy)
            workspace.write_file("sample.py", buggy)
            self.assertEqual(run_tests(str(workspace.workspace))["passed"], 0)

            for path in Path(root).rglob("*"):
                if path.is_file():
                    path.chmod(0o600)

    def test_round_archive_restored_to_different_root_runs_restored_student_edits(self):
        from orchestrator.scoring import run_tests, run_secret_tests

        with tempfile.TemporaryDirectory() as original_root, tempfile.TemporaryDirectory() as restored_root:
            try:
                with patch.object(repo_cloner, "WORKSPACES_DIR", original_root):
                    source = Path(original_root) / str(uuid4())
                    source.mkdir()
                    buggy = "def result(): return 0\n"
                    fixed = "def result(): return 1\n"
                    (source / "sample.py").write_text(buggy, encoding="utf-8")
                    (source / "challenge_state.json").write_text(json.dumps({
                        "workspace_path": str(source),
                        "target_file": "sample.py",
                        "sabotaged_code": buggy,
                    }), encoding="utf-8")
                    runner = (
                        "import sys\nimport json\n"
                        f"sys.path.insert(0, {str(source)!r})\n"
                        "from sample import result\n"
                        "ok = result() == 1\n"
                        "status = 'PASS' if ok else 'FAIL'\n"
                        "print('__CHALLENGE_RESULT__' + json.dumps({'passed': int(ok), 'total': 1, "
                        "'per_test': [{'num': 1, 'status': status}]}))\n"
                    )
                    private = ensure_private_workspace_dir(source)
                    for name in ("challenge_run_public.py", "challenge_run_secret.py"):
                        (private / name).write_text(runner, encoding="utf-8")
                    (private / "secret_tests.json").write_text('{"secret_tests": []}', encoding="utf-8")
                    manifest = create_challenge_round(source)
                    archive = create_challenge_round_archive(manifest["round_id"])

                with patch.object(repo_cloner, "WORKSPACES_DIR", restored_root), patch(
                    "supabase_challenge_rounds.load_challenge_round", return_value=(manifest, archive)
                ) as load_round:
                    workspace_path, restored_manifest = create_challenge_from_round(
                        manifest["round_id"], str(uuid4())
                    )
                    load_round.assert_called_once_with(manifest["round_id"], "local")
                    workspace = ChallengeWorkspace(workspace_path)
                    self.assertNotEqual(Path(original_root).resolve(), Path(restored_root).resolve())
                    self.assertEqual(workspace.workspace.parent, Path(restored_root).resolve())
                    self.assertEqual(restored_manifest["artifact_hash"], manifest["artifact_hash"])
                    self.assertEqual(restored_manifest["tests_hash"], manifest["tests_hash"])
                    for stage, code, expected_passed in (
                        ("initial", buggy, 0), ("fixed", fixed, 1), ("reverted", buggy, 0)
                    ):
                        workspace.write_file("sample.py", code)
                        for visibility, run in (("public", run_tests), ("secret", run_secret_tests)):
                            with self.subTest(stage=stage, visibility=visibility):
                                result = run(str(workspace.workspace))
                                self.assertEqual(result["total"], 1, result)
                                self.assertEqual(result["passed"], expected_passed, result)
                                self.assertEqual(result["all_passed"], bool(expected_passed), result)
                                self.assertEqual(result["per_test"][0]["status"],
                                                 "PASS" if expected_passed else "FAIL", result)
                        self.assertEqual((source / "sample.py").read_text(encoding="utf-8"), buggy)
                    for name in ("challenge_run_public.py", "challenge_run_secret.py"):
                        self.assertEqual((private / name).read_text(encoding="utf-8"), runner)
            finally:
                for root in (original_root, restored_root):
                    for path in Path(root).rglob("*"):
                        if path.is_file():
                            path.chmod(0o600)

    def test_round_join_rejects_modified_template(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            source = Path(root) / str(uuid4())
            source.mkdir()
            (source / "sample.py").write_text("value = 0\n", encoding="utf-8")
            (source / "challenge_state.json").write_text(json.dumps({
                "target_file": "sample.py",
                "sabotaged_code": "value = 0\n",
            }), encoding="utf-8")
            private_dir = ensure_private_workspace_dir(source)
            for name in ("challenge_run_public.py", "challenge_run_secret.py", "secret_tests.json"):
                (private_dir / name).write_text(name, encoding="utf-8")

            round_info = create_challenge_round(source)
            template_file = Path(root) / ".rounds" / round_info["round_id"] / "workspace" / "sample.py"
            template_file.write_text("value = 1\n", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "integrity"):
                create_challenge_from_round(round_info["round_id"], str(uuid4()))

            for path in Path(root).rglob("*"):
                if path.is_file():
                    path.chmod(0o600)

    def test_round_is_restored_from_persistent_bundle_after_local_cache_is_removed(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            source = Path(root) / str(uuid4())
            source.mkdir()
            (source / "main.py").write_text("def result(): return 0\n", encoding="utf-8")
            (source / "challenge_state.json").write_text(json.dumps({
                "github_url": "https://github.com/acme/demo",
                "target_file": "main.py",
                "sabotaged_code": "def result(): return 0\n",
            }), encoding="utf-8")
            private = ensure_private_workspace_dir(source)
            for name in ("challenge_run_public.py", "challenge_run_secret.py", "secret_tests.json"):
                (private / name).write_text(name, encoding="utf-8")

            manifest = create_challenge_round(source, timer_minutes=20)
            archive = create_challenge_round_archive(manifest["round_id"])
            delete_challenge_round(manifest["round_id"])
            partial_round_dir = Path(root) / ".rounds" / manifest["round_id"]
            partial_round_dir.mkdir(parents=True)
            (partial_round_dir / "partial.tmp").write_text("interrupted publish", encoding="utf-8")

            with patch("supabase_challenge_rounds.load_challenge_round", return_value=(manifest, archive)):
                workspace_path, restored_manifest = create_challenge_from_round(manifest["round_id"], str(uuid4()))

            challenge = ChallengeWorkspace(workspace_path)
            self.assertEqual(restored_manifest["artifact_hash"], manifest["artifact_hash"])
            self.assertEqual(challenge.read_file("main.py"), "def result(): return 0\n")
            self.assertEqual(challenge.secret_tests, [])

    def test_round_normalizes_absolute_source_target_for_joining_workspace(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            source = Path(root) / str(uuid4())
            source.mkdir()
            target = source / "nested" / "main.py"
            target.parent.mkdir()
            target.write_text("value = 1\n", encoding="utf-8")
            (source / "challenge_state.json").write_text(json.dumps({
                "workspace_path": str(source),
                "target_file": str(target),
                "sabotaged_code": "value = 1\n",
            }), encoding="utf-8")
            private_dir = ensure_private_workspace_dir(source)
            for name in ("challenge_run_public.py", "challenge_run_secret.py", "secret_tests.json"):
                (private_dir / name).write_text(name, encoding="utf-8")

            manifest = create_challenge_round(source)
            workspace_path, _ = create_challenge_from_round(manifest["round_id"], str(uuid4()))
            challenge = ChallengeWorkspace(workspace_path)

            self.assertEqual(challenge.target_file, "nested/main.py")
            self.assertEqual(challenge.read_file(challenge.target_file), "value = 1\n")

    def test_workspace_lists_and_edits_only_visible_python_files(self):
        with tempfile.TemporaryDirectory() as root:
            workspace = Path(root) / "user" / "challenge"
            workspace.mkdir(parents=True)
            (workspace / "main.py").write_text("value = 1\n", encoding="utf-8")
            (workspace / "challenge_run.py").write_text("print('Test 1: [PASS]')\n", encoding="utf-8")
            (workspace / "challenge_run_secret.py").write_text("secret", encoding="utf-8")
            (workspace / ".metadata").mkdir()
            (workspace / ".metadata" / "private.py").write_text("private", encoding="utf-8")
            (workspace / "challenge_state.json").write_text(json.dumps({
                "target_file": "main.py",
                "sabotaged_code": "value = 0\n",
            }), encoding="utf-8")

            with patch.object(repo_cloner, "WORKSPACES_DIR", root):
                challenge = ChallengeWorkspace(workspace)
                self.assertEqual(challenge.list_python_files(), ["main.py"])
                self.assertEqual(challenge.read_file("main.py"), "value = 1\n")
                challenge.write_file("main.py", "value = 2\n")
                self.assertEqual(challenge.read_file("main.py"), "value = 2\n")
                challenge.reset_target()
                self.assertEqual(challenge.read_file("main.py"), "value = 0\n")

                for blocked_path in (
                    "../outside.py",
                    ".metadata/private.py",
                    "challenge_run.py",
                    "challenge_run_secret.py",
                    "nested/challenge_run_secret.py",
                ):
                    with self.subTest(path=blocked_path):
                        with self.assertRaises(ValueError):
                            challenge.read_file(blocked_path)

    def test_workspace_outside_workspaces_root_is_rejected(self):
        with tempfile.TemporaryDirectory() as root, tempfile.TemporaryDirectory() as outside:
            with patch.object(repo_cloner, "WORKSPACES_DIR", root):
                with self.assertRaises(ValueError):
                    ChallengeWorkspace(outside)

    def test_legacy_secret_artifacts_are_moved_out_of_workspace(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            workspace = Path(root) / "attempt-legacy"
            workspace.mkdir()
            (workspace / "main.py").write_text("def result(): return 1\n", encoding="utf-8")
            (workspace / "challenge_run_secret.py").write_text("secret runner", encoding="utf-8")
            (workspace / ".metadata").mkdir()
            (workspace / ".metadata" / "challenge_run_secret.py").write_text("secret metadata runner", encoding="utf-8")
            state_path = workspace / "challenge_state.json"
            state_path.write_text(json.dumps({
                "target_file": "main.py",
                "sabotaged_code": "def result(): return 0\n",
                "secret_tests": [{"args": "()", "expected": 1}],
            }), encoding="utf-8")

            challenge = ChallengeWorkspace(workspace)
            private_dir = private_workspace_dir(workspace)
            stored_state = json.loads(state_path.read_text(encoding="utf-8"))

            self.assertEqual(challenge.secret_tests, [{"args": "()", "expected": 1}])
            self.assertNotIn("secret_tests", stored_state)
            self.assertTrue((private_dir / "secret_tests.json").is_file())
            self.assertTrue((private_dir / "challenge_run_secret.py").is_file())
            self.assertFalse((workspace / "challenge_run_secret.py").exists())
            self.assertFalse((workspace / ".metadata" / "challenge_run_secret.py").exists())

            for path in private_dir.rglob("*"):
                if path.is_file():
                    path.chmod(0o600)


if __name__ == "__main__":
    unittest.main()
