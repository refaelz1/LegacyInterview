"""Load approved challenge-generation prompt supplements and record safe failure metadata."""

from __future__ import annotations

import json
import logging
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


logger = logging.getLogger("legacy_generation_prompts")
PROMPTS_TABLE = "challenge_generation_prompt_rules"
FAILURES_TABLE = "challenge_generation_failures"
RUNS_TABLE = "challenge_generation_runs"
EVENTS_TABLE = "challenge_generation_events"
PROMPT_KEYS = {"function_selection", "test_generation", "bug_injection"}


def _configuration() -> tuple[str, str] | None:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SECRET_KEY", "").strip() or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key or not url.startswith("https://"):
        return None
    return url, key


def _headers(key: str, *, prefer: str = "return=minimal") -> dict[str, str]:
    headers = {
        "apikey": key,
        "Accept": "application/json",
        "Content-Type": "application/json",
        "Prefer": prefer,
    }
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def load_generation_prompt_supplements() -> dict[str, dict[str, Any]]:
    """Fetch active, versioned prompt supplements; use code defaults if unavailable."""
    configured = _configuration()
    if configured is None:
        return {}
    url, key = configured
    query = urlencode({
        "select": "prompt_key,revision,instructions",
        "active": "eq.true",
        "order": "revision.desc",
    })
    request = Request(
        f"{url}/rest/v1/{PROMPTS_TABLE}?{query}",
        headers=_headers(key, prefer="return=representation"),
        method="GET",
    )
    try:
        with urlopen(request, timeout=5) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except (HTTPError, TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        logger.warning("Generation prompt supplements unavailable: %s", type(exc).__name__)
        return {}
    if not isinstance(rows, list):
        logger.warning("Generation prompt supplements returned an invalid response")
        return {}

    supplements: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        prompt_key = str(row.get("prompt_key") or "")
        instructions = str(row.get("instructions") or "").strip()
        try:
            revision = int(row.get("revision", 0))
        except (TypeError, ValueError):
            continue
        if prompt_key not in PROMPT_KEYS or not instructions or revision < 1:
            continue
        current = supplements.get(prompt_key)
        if current is None or revision > current["revision"]:
            supplements[prompt_key] = {"revision": revision, "instructions": instructions[:6000]}
    return supplements


def record_generation_failures(generation_id: str, failures: list[dict[str, Any]]) -> None:
    """Best-effort append of categorized failure metadata; never stores source or identity data."""
    if not generation_id or not failures:
        return
    configured = _configuration()
    if configured is None:
        return
    url, key = configured
    rows = []
    for failure in failures[:100]:
        stage = str(failure.get("stage") or "")[:60]
        failure_code = str(failure.get("failure_code") or "")[:80]
        if not stage or not failure_code:
            continue
        rows.append({
            "generation_id": str(generation_id)[:80],
            "stage": stage,
            "failure_code": failure_code,
            "prompt_key": str(failure.get("prompt_key") or "")[:60] or None,
            "prompt_revision": failure.get("prompt_revision"),
            "attempt_number": max(1, int(failure.get("attempt_number", 1))),
            "valid_test_count": failure.get("valid_test_count"),
            "total_test_count": failure.get("total_test_count"),
            "error_detail": str(failure.get("error_detail") or "")[:2000] or None,
        })
    if not rows:
        return
    request = Request(
        f"{url}/rest/v1/{FAILURES_TABLE}",
        data=json.dumps(rows).encode("utf-8"),
        headers=_headers(key),
        method="POST",
    )
    try:
        with urlopen(request, timeout=5):
            return
    except (HTTPError, TimeoutError, URLError, OSError, TypeError, ValueError) as exc:
        logger.warning("Generation failure telemetry unavailable: %s", type(exc).__name__)


def record_generation_run(generation_id: str, **fields: dict) -> None:
    configured = _configuration()
    if not configured or not generation_id:
        return
    url, key = configured
    metadata = fields.pop("metadata", {})
    if not isinstance(metadata, dict):
        metadata = {}
    blocked = ("api_key", "secret", "password", "authorization", "token", "source_code", "code")
    safe_metadata = {}
    for key_name, value in metadata.items():
        if any(marker in str(key_name).lower() for marker in blocked):
            continue
        safe_metadata[str(key_name)[:80]] = str(value)[:10000]
    row = {"generation_id": str(generation_id)[:80]}
    for field in ("course_id", "source", "github_url", "nesting_level", "num_bugs", "refactoring_enabled", "timer_minutes", "status", "duration_ms", "error_type", "error_message", "progress_max"):
        if field in fields:
            value = fields[field]
            if field in {"github_url", "error_type", "error_message", "course_id", "source", "status"}:
                value = str(value)[:2000] if value is not None else None
            elif field == "progress_max":
                value = max(0, min(100, int(value or 0)))
            row[field] = value
    if safe_metadata:
        row["metadata"] = safe_metadata
    query = urlencode({"on_conflict": "generation_id"})
    request = Request(
        f"{url}/rest/v1/{RUNS_TABLE}?{query}",
        data=json.dumps(row).encode("utf-8"),
        headers=_headers(key, prefer="resolution=merge-duplicates,return=minimal"),
        method="POST",
    )
    try:
        with urlopen(request, timeout=5):
            return
    except (HTTPError, TimeoutError, URLError, OSError, TypeError, ValueError) as exc:
        logger.warning("Generation run telemetry unavailable: %s", type(exc).__name__)


def record_generation_event(generation_id: str, stage: str, event_type: str, progress: int | None = None, message: str = "", payload: dict | None = None) -> None:
    configured = _configuration()
    if not configured or not generation_id:
        return
    url, key = configured
    safe_payload = payload if isinstance(payload, dict) else {}
    blocked = ("api_key", "secret", "password", "authorization", "token", "source_code", "code")
    filtered_payload = {}
    for key_name, value in safe_payload.items():
        normalized_key = str(key_name).lower()
        if normalized_key in {"input_tokens", "output_tokens"}:
            try:
                token_count = int(value)
            except (TypeError, ValueError):
                continue
            if token_count >= 0:
                filtered_payload[normalized_key] = str(token_count)
        elif not any(marker in normalized_key for marker in blocked):
            filtered_payload[str(key_name)[:80]] = str(value)[:10000]
    safe_payload = filtered_payload
    row = {
        "generation_id": str(generation_id)[:80],
        "stage": str(stage)[:60],
        "event_type": str(event_type)[:40],
        "progress": max(0, min(100, int(progress))) if progress is not None else None,
        "message": str(message)[:500] or None,
        "payload": safe_payload,
    }
    request = Request(
        f"{url}/rest/v1/{EVENTS_TABLE}",
        data=json.dumps(row).encode("utf-8"),
        headers=_headers(key),
        method="POST",
    )
    try:
        with urlopen(request, timeout=5):
            return
    except (HTTPError, TimeoutError, URLError, OSError, TypeError, ValueError) as exc:
        logger.warning("Generation event telemetry unavailable: %s", type(exc).__name__)