from unittest.mock import Mock, patch

from architect.graph import _tracked_node
from orchestrator.nodes import node_run_bug_generator


def test_legacy_orchestrator_passes_architect_graph_configuration():
    graph = Mock()
    graph.invoke.return_value = {
        "clone_path": "workspace",
        "target_file": "sample.py",
        "original_code": "original",
        "sabotaged_code": "buggy",
        "test_cases": [],
    }
    state = {
        "github_url": "https://github.com/acme/demo",
        "difficulty_level": 4,
        "num_bugs": 2,
        "port": 7860,
        "share": False,
        "refactoring_enabled": True,
        "debug_mode": True,
    }

    with patch("architect.graph.build_graph", return_value=graph):
        node_run_bug_generator(state)

    architect_state = graph.invoke.call_args.args[0]
    assert architect_state["nesting_level"] == 4
    assert architect_state["refactoring_enabled"] is True
    assert architect_state["debug_mode"] is True


def test_architect_node_reports_its_stage_before_work_begins():
    progress = Mock()
    node = _tracked_node("sabotage_init", lambda state: {**state, "done": True}, progress)

    assert node.invoke({"value": 1}) == {"value": 1, "done": True}
    progress.assert_called_once_with(26, "Generating bugs and test cases")
