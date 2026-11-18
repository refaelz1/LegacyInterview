import json
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from unittest.mock import patch

from architect import repo_cloner
from architect.private_artifacts import private_workspace_dir
from backend.event_log import append_workspace_event


class EventLogTests(unittest.TestCase):
    def test_events_are_private_typed_jsonl_without_free_text(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            workspace = Path(root) / "attempt-1"
            workspace.mkdir()
            append_workspace_event(
                workspace,
                "public_tests_run",
                passed=3,
                total=5,
                round_id="round-1",
            )

            event_path = private_workspace_dir(workspace) / "event_log.jsonl"
            event = json.loads(event_path.read_text(encoding="utf-8"))

            self.assertEqual(event["event_type"], "public_tests_run")
            self.assertEqual(event["workspace_id"], "attempt-1")
            self.assertEqual(event["round_id"], "round-1")
            self.assertEqual((event["passed"], event["total"]), (3, 5))
            self.assertNotIn("message", event)
            self.assertNotIn("code", event)
            self.assertEqual(event_path.parent.parent.name, ".private")
            if os.name != "nt":
                self.assertEqual(event_path.stat().st_mode & 0o777, 0o600)

    def test_concurrent_appends_preserve_every_complete_json_line(self):
        event_count = 64
        round_id = "round-" + "x" * 8192
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            workspace = Path(root) / "concurrent-attempt"
            workspace.mkdir()

            def append_event(attempt_number):
                append_workspace_event(
                    workspace,
                    "submission_received",
                    attempt_number=attempt_number,
                    round_id=round_id,
                )

            with ThreadPoolExecutor(max_workers=8) as executor:
                list(executor.map(append_event, range(event_count)))

            event_path = private_workspace_dir(workspace) / "event_log.jsonl"
            contents = event_path.read_text(encoding="utf-8")
            lines = contents.splitlines()
            self.assertTrue(contents.endswith("\n"))
            self.assertEqual(len(lines), event_count)
            events = [json.loads(line) for line in lines]
            self.assertEqual({event["attempt_number"] for event in events}, set(range(event_count)))
            self.assertEqual(len({event["event_id"] for event in events}), event_count)
            for event in events:
                self.assertEqual(event["event_type"], "submission_received")
                self.assertEqual(event["workspace_id"], "concurrent-attempt")
                self.assertEqual(event["round_id"], round_id)

    def test_event_log_rejects_unknown_types_and_free_text_fields(self):
        with tempfile.TemporaryDirectory() as root, patch.object(repo_cloner, "WORKSPACES_DIR", root):
            workspace = Path(root) / "attempt-1"
            workspace.mkdir()
            with self.assertRaises(ValueError):
                append_workspace_event(workspace, "unknown_event")
            with self.assertRaises(ValueError):
                append_workspace_event(workspace, "hint_given", message="private chat text")


if __name__ == "__main__":
    unittest.main()