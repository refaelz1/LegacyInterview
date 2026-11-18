"""Append privacy-minimized, typed challenge lifecycle events."""

from __future__ import annotations

import json
import threading
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from architect.private_artifacts import ensure_private_workspace_dir

EVENT_TYPES = frozenset({
    "challenge_started",
    "challenge_round_joined",
    "file_saved",
    "challenge_reset",
    "public_tests_run",
    "hint_requested",
    "hint_given",
    "submission_received",
    "submission_completed",
    "reflection_saved",
})

_EVENT_LOCK = threading.Lock()
_SAFE_FIELDS = {"round_id", "submission_id", "hints_used", "passed", "total", "attempt_number"}


def append_workspace_event(workspace_path: str | Path, event_type: str, **fields: str | int) -> None:
    if event_type not in EVENT_TYPES:
        raise ValueError("Unsupported challenge event type")
    if any(key not in _SAFE_FIELDS or not isinstance(value, (str, int)) for key, value in fields.items()):
        raise ValueError("Unsupported event field")

    private_dir = ensure_private_workspace_dir(workspace_path)
    event_path = private_dir / "event_log.jsonl"
    event = {
        "event_id": str(uuid4()),
        "occurred_at": datetime.now(timezone.utc).isoformat(),
        "event_type": event_type,
        "workspace_id": Path(workspace_path).name,
        **fields,
    }
    with _EVENT_LOCK:
        with event_path.open("a", encoding="utf-8") as output:
            output.write(json.dumps(event, ensure_ascii=False, separators=(",", ":")) + "\n")
        event_path.chmod(0o600)