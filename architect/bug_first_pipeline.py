"""Bug-first challenge pipeline feature behind an explicit environment flag."""

from __future__ import annotations

import ast
import os
from collections.abc import Callable


PIPELINE_ENV = "CHALLENGE_PIPELINE"
LEGACY_PIPELINE = "legacy"
BUG_FIRST_PIPELINE = "bug_first"


def get_challenge_pipeline_variant() -> str:
    variant = os.getenv(PIPELINE_ENV, BUG_FIRST_PIPELINE).strip().lower()
    return variant if variant in {LEGACY_PIPELINE, BUG_FIRST_PIPELINE} else LEGACY_PIPELINE


def build_selected_graph(progress_callback: Callable[[int, str], None] | None = None):
    from architect.graph import build_graph

    variant = get_challenge_pipeline_variant()
    if variant == BUG_FIRST_PIPELINE:
        # Bug-first behavior is selected inside architect nodes from the environment flag.
        return build_graph(progress_callback=progress_callback)
    return build_graph(progress_callback=progress_callback)


def validate_challenge_contract(result: dict) -> tuple[bool, str]:
    public_tests = result.get("public_tests") or []
    secret_tests = result.get("secret_tests") or []
    if len(public_tests) < 5:
        return False, "Bug-first pipeline requires at least 5 public tests"
    if len(secret_tests) < 5:
        return False, "Bug-first pipeline requires at least 5 secret tests"

    target_file = str(result.get("target_file") or "")
    sabotaged_code = str(result.get("sabotaged_code") or "")
    if not target_file or not sabotaged_code:
        return False, "Bug-first pipeline requires a target file and sabotaged source"

    try:
        ast.parse(sabotaged_code)
    except SyntaxError as exc:
        return False, f"Generated source is syntactically invalid: {exc}"

    return True, ""
