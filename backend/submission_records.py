"""Build and persist submission records without depending on Gradio."""

from __future__ import annotations

import ast
import difflib
import json
import os
from datetime import datetime
from pathlib import Path
from typing import Any

from challenge_runtime import ChallengeWorkspace


def _extract_function_source(code: str, function_name: str) -> str:
    try:
        tree = ast.parse(code)
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.name == function_name:
                return "\n".join(code.splitlines()[node.lineno - 1:node.end_lineno])
    except (SyntaxError, ValueError):
        pass
    return ""


def _apply_one_bug_fix(
    current_code: str,
    function_name: str,
    original_source: str,
    sabotaged_source: str,
) -> str | None:
    function_in_code = _extract_function_source(current_code, function_name)
    if not function_in_code:
        return None

    if function_in_code.strip() == sabotaged_source.strip():
        fixed_function = original_source.rstrip("\r\n")
        if fixed_function == function_in_code:
            return None
        return current_code.replace(function_in_code, fixed_function, 1)

    matcher = difflib.SequenceMatcher(None, original_source, sabotaged_source, autojunk=False)
    fixed_function = function_in_code
    changed = False
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        original_fragment = original_source[i1:i2]
        sabotaged_fragment = sabotaged_source[j1:j2]
        if not original_fragment.strip() and not sabotaged_fragment.strip():
            continue
        if tag in ("replace", "insert"):
            if not sabotaged_fragment.strip():
                continue
            original_context = i1
            sabotaged_context = j1
            while original_context > 0 and sabotaged_context > 0:
                original_char = original_source[original_context - 1]
                sabotaged_char = sabotaged_source[sabotaged_context - 1]
                if original_char != sabotaged_char or not (original_char.isalnum() or original_char == "_"):
                    break
                original_context -= 1
                sabotaged_context -= 1
            search = sabotaged_source[sabotaged_context:j2]
            replacement = original_source[original_context:i2]
            if search and search in fixed_function:
                fixed_function = fixed_function.replace(search, replacement, 1)
                changed = True
            elif sabotaged_fragment and sabotaged_fragment in fixed_function:
                fixed_function = fixed_function.replace(sabotaged_fragment, original_fragment, 1)
                changed = True
        elif tag == "delete" and original_fragment.strip():
            context_left = sabotaged_source[max(0, j1 - 30):j1]
            context_right_raw = sabotaged_source[j2:j2 + 20]
            newline = context_right_raw.find("\n")
            context_right = context_right_raw[:newline] if newline != -1 else context_right_raw
            for trim in range(len(context_left)):
                search = context_left[trim:] + context_right
                replacement = context_left[trim:] + original_fragment + context_right
                if search and search in fixed_function:
                    fixed_function = fixed_function.replace(search, replacement, 1)
                    changed = True
                    break

    if not changed or fixed_function == function_in_code:
        return None
    fixed = current_code.replace(function_in_code, fixed_function, 1)
    return fixed if fixed != current_code else None


def expected_fixed_code(workspace: ChallengeWorkspace) -> str | None:
    data = workspace.data

    function_names = data.get("bug_func_names") or workspace.bug_func_names
    sabotaged_sources = data.get("bug_func_sources_list") or []
    original_sources = data.get("original_bug_func_sources_list") or []
    if not function_names and workspace.bug_func_name:
        function_names = [workspace.bug_func_name]
    if not sabotaged_sources:
        sabotaged_sources = [data.get("bug_func_source", "")]
    if not original_sources:
        original_sources = [
            workspace.original_bug_func_source
            or _extract_function_source(workspace.original_code, workspace.bug_func_name)
        ]
    if not function_names:
        return None

    target_rel = workspace.target_path.relative_to(workspace.workspace).as_posix()
    current_code = workspace.sabotaged_files.get(target_rel) or workspace.sabotaged_code
    changed = False
    for name, original_source, sabotaged_source in zip(function_names, original_sources, sabotaged_sources):
        if not original_source or not sabotaged_source:
            continue
        patched = _apply_one_bug_fix(current_code, name, original_source, sabotaged_source)
        if patched is not None:
            current_code = patched
            changed = True
    return current_code if changed else None


def _submission_outcome(result: dict[str, Any]) -> str:
    if not result.get("touched_bug_function", True):
        return "wrong_location" if result.get("changed_function_names") else "no_attempt"
    if result.get("all_passed"):
        return "full_fix"
    before = result.get("before_passed", 0)
    after = result.get("passed", 0)
    if after > before:
        return "partial_fix"
    if after < before:
        return "regression"
    return "attempted_no_improvement"


def _plain_diff(before: str, after: str, from_label: str, to_label: str) -> str:
    before_lines = before.replace("\r\n", "\n").replace("\r", "\n").splitlines(keepends=True)
    after_lines = after.replace("\r\n", "\n").replace("\r", "\n").splitlines(keepends=True)
    return "".join(difflib.unified_diff(before_lines, after_lines, fromfile=from_label, tofile=to_label, lineterm=""))


def build_submission_record(
    workspace: ChallengeWorkspace,
    identity: dict[str, str],
    submitted_code: str,
    result: dict[str, Any],
    hints_used: int,
    chat_history: list[dict[str, Any]],
    hint_history: list[dict[str, Any]],
    attempt_number: int,
    self_assessment: dict[str, Any],
    round_id: str | None = None,
    course_id: str = "local",
) -> dict[str, Any]:
    now = datetime.now().astimezone()
    expected_code = expected_fixed_code(workspace) or workspace.original_code
    challenge_id = f"{workspace.workspace.name}:{workspace.target_file}:{workspace.function_name or 'unknown'}"
    outcome = _submission_outcome(result)

    return {
        "submission_id": now.strftime("%Y%m%d_%H%M%S_%f"),
        "timestamp": now.isoformat(),
        "student": {
            "name": identity.get("display_name") or identity.get("username") or "Anonymous",
            "email": identity.get("email", ""),
            "auth_provider": identity.get("provider", ""),
            "provider_user_id": identity.get("user_id", ""),
            "profile_url": identity.get("profile_url", ""),
        },
        "challenge": {
            "challenge_id": challenge_id,
            "workspace_id": workspace.workspace.name,
            "created_at": workspace.data.get("challenge_created_at", ""),
            "challenge_summary": workspace.challenge_summary,
            "workspace_name": workspace.workspace.name,
            "repo_url": workspace.github_url,
            "round_id": round_id,
            "course_id": course_id,
            "target_file": workspace.target_file,
            "function_name": workspace.function_name,
            "bug_func_name": workspace.bug_func_name,
            "bug_func_names": workspace.bug_func_names,
            "bug_description": workspace.bug_description,
            "difficulty_level": workspace.nesting_level,
            "refactoring_enabled": workspace.refactoring_enabled,
            "debug_mode": workspace.debug_mode,
            "challenge_prompt": workspace.readme(),
            "original_code": workspace.original_code,
            "buggy_code": workspace.sabotaged_code,
            "expected_fixed_code": expected_code,
            "public_tests": workspace.public_tests,
            "secret_tests": workspace.secret_tests,
        },
        "submission": {
            "attempt_number": attempt_number,
            "submitted_at": now.isoformat(),
            "self_assessment": self_assessment,
            "hints_used": hints_used,
            "chat_history": chat_history,
            "hint_history": hint_history,
            "student_code": submitted_code,
            "student_diff": _plain_diff(
                workspace.sabotaged_code,
                submitted_code,
                f"received/{workspace.target_file}",
                f"student/{workspace.target_file}",
            ),
            "changed_function_names": result.get("changed_function_names", []),
            "changed_functions": result.get("changed_functions", []),
            "bug_function_names": result.get("bug_function_names", []),
            "touched_bug_function": result.get("touched_bug_function", False),
        },
        "tests": {
            "before_passed": result.get("before_passed", 0),
            "before_total": result.get("before_total", 0),
            "public_passed": result.get("public_passed", 0),
            "public_total": result.get("public_total", 0),
            "secret_passed": result.get("secret_passed", 0),
            "secret_total": result.get("secret_total", 0),
            "passed_tests": result.get("passed", 0),
            "total_tests": result.get("total_tests", 0),
            "all_passed": result.get("all_passed", False),
            "per_test_before": result.get("per_test_before", []),
            "per_test_after": result.get("per_test_after", []),
            "public_output": result.get("public_output", ""),
            "secret_output": result.get("secret_output", ""),
            "test_output": result.get("test_output", ""),
        },
        "scoring": {
            "llm_score": result.get("llm_score"),
            "llm_explanation": result.get("llm_explanation", ""),
            "hint_penalty": result.get("hint_penalty", 0),
            "scope_penalty": result.get("scope_penalty", 0),
            "unrelated_functions": result.get("unrelated_functions", []),
            "total_score": result.get("total_score", 0),
            "test_score": result.get("test_score", 0),
            "correct_location": result.get("correct_location", False),
            "submission_outcome": outcome,
        },
        "system": {
            "llm_provider": os.getenv("LLM_PROVIDER", ""),
            "llm_model": os.getenv("LLM_MODEL", ""),
            "agent_model": os.getenv("AGENT_MODEL", ""),
        },
        "cloud": {
            "supabase": {"status": "pending", "error": ""},
        },
    }
