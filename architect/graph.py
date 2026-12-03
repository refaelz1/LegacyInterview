from collections.abc import Callable

from langgraph.graph import StateGraph, END
from langchain_core.runnables import RunnableLambda

from architect.state import ArchitectState
from architect.nodes import (
    node_clone_repo,
    node_map_files,
    node_sabotage_init,
    node_inflate_hierarchy,
    node_obfuscation_level_1,
    node_obfuscation_level_2,
    node_verify_sabotage,
    node_add_misleading_comments,
    node_overwrite_file,
    node_deploy,
    node_done,
)


_PROGRESS_STEPS = {
    "clone_repo": (5, "Cloning repository"),
    "map_files": (14, "Finding Python files and candidate functions"),
    "sabotage_init": (26, "Generating bugs and test cases"),
    "inflate_hierarchy": (56, "Building the challenge call chain"),
    "obfuscation_level_1": (66, "Applying refactoring camouflage"),
    "obfuscation_level_2": (74, "Applying control-flow transformations"),
    "verify_sabotage": (84, "Verifying generated tests"),
    "add_misleading_comments": (91, "Preparing challenge instructions"),
    "overwrite_file": (95, "Writing challenge files"),
    "deploy": (97, "Preparing private tests"),
    "done": (99, "Finalizing challenge"),
}


def _tracked_node(node_name: str, node: Callable, progress_callback: Callable | None) -> RunnableLambda:
    def run(state):
        import time
        started = time.monotonic()
        start_progress, start_message = _PROGRESS_STEPS[node_name]
        if progress_callback:
            progress_callback(start_progress, start_message)

        from threading import Event, Thread
        stop_heartbeat = Event()

        def heartbeat() -> None:
            substeps = {
                "inflate_hierarchy": ((58, "Mapping call paths"), (61, "Adding helper functions"), (64, "Checking call-chain integrity")),
                "verify_sabotage": ((86, "Running public tests"), (89, "Running secret tests")),
            }.get(node_name, ())
            for subprogress, submessage in substeps:
                if stop_heartbeat.wait(4):
                    return
                if progress_callback:
                    progress_callback(subprogress, f"{submessage}…")

        heartbeat_thread = Thread(target=heartbeat, name=f"challenge-progress-{node_name}", daemon=True)
        heartbeat_thread.start()
        try:
            result = node(state)
            timings = result.setdefault("node_timings", {})
            timings[node_name] = round(time.monotonic() - started, 3)
            return result
        finally:
            stop_heartbeat.set()
            heartbeat_thread.join(timeout=0.1)

    return RunnableLambda(run)


def _route_after_inflation(state: ArchitectState) -> str:
    """If refactoring enabled, apply obfuscation; otherwise skip to verify."""
    if state["refactoring_enabled"]:
        return "obfuscation_level_1"
    return "verify_sabotage"


def build_graph(progress_callback: Callable[[int, str], None] | None = None) -> StateGraph:
    builder = StateGraph(ArchitectState)

    # Phase 1: Environment & Discovery
    builder.add_node("clone_repo",          _tracked_node("clone_repo", node_clone_repo, progress_callback))
    builder.add_node("map_files",           _tracked_node("map_files", node_map_files, progress_callback))

    # Phase 2: Sabotage
    builder.add_node("sabotage_init",       _tracked_node("sabotage_init", node_sabotage_init, progress_callback))
    builder.add_node("inflate_hierarchy",   _tracked_node("inflate_hierarchy", node_inflate_hierarchy, progress_callback))

    # Phase 3: Optional Refactoring (if enabled)
    builder.add_node("obfuscation_level_1", _tracked_node("obfuscation_level_1", node_obfuscation_level_1, progress_callback))
    builder.add_node("obfuscation_level_2", _tracked_node("obfuscation_level_2", node_obfuscation_level_2, progress_callback))

    # Phase 4: Verification & Deployment
    builder.add_node("verify_sabotage",     _tracked_node("verify_sabotage", node_verify_sabotage, progress_callback))
    builder.add_node("add_misleading_comments", _tracked_node("add_misleading_comments", node_add_misleading_comments, progress_callback))
    builder.add_node("overwrite_file",      _tracked_node("overwrite_file", node_overwrite_file, progress_callback))
    builder.add_node("deploy",              _tracked_node("deploy", node_deploy, progress_callback))
    builder.add_node("done",                _tracked_node("done", node_done, progress_callback))

    # Edges
    builder.set_entry_point("clone_repo")
    builder.add_edge("clone_repo",    "map_files")
    builder.add_edge("map_files",     "sabotage_init")
    builder.add_edge("sabotage_init", "inflate_hierarchy")

    # After inflation: if refactoring → obfuscate, else → verify
    builder.add_conditional_edges(
        "inflate_hierarchy",
        _route_after_inflation,
        {
            "obfuscation_level_1": "obfuscation_level_1",
            "verify_sabotage":     "verify_sabotage",
        },
    )

    # Refactoring chain: obfuscate → spaghettify → verify
    builder.add_edge("obfuscation_level_1", "obfuscation_level_2")
    builder.add_edge("obfuscation_level_2", "verify_sabotage")

    builder.add_edge("verify_sabotage",     "add_misleading_comments")
    builder.add_edge("add_misleading_comments", "overwrite_file")
    builder.add_edge("overwrite_file",      "deploy")
    builder.add_edge("deploy",              "done")
    builder.add_edge("done",                END)

    return builder.compile()
