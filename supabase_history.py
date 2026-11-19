"""Owner-scoped summary queries for student attempt history."""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class HistoryStoreError(RuntimeError):
    pass


def _course_id(course_id: str | None = None) -> str:
    return str(course_id or os.getenv("COURSE_ID") or os.getenv("SPACE_ID") or "local").strip()


def _configuration() -> tuple[str, str] | None:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SECRET_KEY", "").strip() or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url and not key:
        return None
    if not url or not key or not url.startswith("https://"):
        raise HistoryStoreError("History storage is not configured correctly")
    return url, key


def _headers(key: str) -> dict[str, str]:
    headers = {"apikey": key, "Accept": "application/json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _get_rows(url: str, key: str, table: str, query: dict[str, str]) -> list[dict[str, Any]]:
    request = Request(
        f"{url}/rest/v1/{table}?{urlencode(query)}",
        headers=_headers(key),
        method="GET",
    )
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        exc.close()
        raise HistoryStoreError(f"History storage returned HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise HistoryStoreError(f"History storage unavailable ({type(exc).__name__})") from None
    if not isinstance(data, list) or any(not isinstance(row, dict) for row in data):
        raise HistoryStoreError("History storage returned an invalid response")
    return data


def get_student_history(
    identity: dict[str, str], limit: int = 50, course_id: str | None = None
) -> dict[str, list[dict[str, Any]]] | None:
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not provider or not user_id or isinstance(limit, bool) or not 1 <= limit <= 100:
        raise HistoryStoreError("Invalid history identity or page size")
    configured = _configuration()
    if configured is None:
        return None
    url, key = configured
    owner_filter = {
        "auth_provider": f"eq.{provider}",
        "provider_user_id": f"eq.{user_id}",
        "course_id": f"eq.{_course_id(course_id)}",
        "limit": str(limit),
    }
    attempts = _get_rows(url, key, "challenge_attempts", {
        **owner_filter,
        "select": "workspace_id,started_at,updated_at,status,hints_used,repo_url,target_file,round_id,submission_count,reflection_saved",
        "order": "updated_at.desc,workspace_id.desc",
    })
    submissions = _get_rows(url, key, "submissions", {
        **owner_filter,
        "select": "submission_id,submitted_at,workspace_id,repo_url,target_file,attempt_number,total_score,passed_tests,total_tests,submission_outcome",
        "order": "submitted_at.desc,submission_id.desc",
    })
    return {"attempts": attempts, "submissions": submissions}


def get_instructor_dashboard(
    identity: dict[str, str], limit: int = 100, course_id: str | None = None
) -> dict[str, list[dict[str, Any]]] | None:
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not provider or not user_id or isinstance(limit, bool) or not 1 <= limit <= 200:
        raise HistoryStoreError("Invalid instructor identity or page size")
    configured = _configuration()
    if configured is None:
        raise HistoryStoreError("Instructor dashboard requires persistent course storage")
    url, key = configured
    rounds = _get_rows(url, key, "challenge_rounds", {
        "select": "round_id,repo_url,target_file,status,created_at,opened_at,closed_at,timer_minutes,chat_messages_per_student,quota_units_per_student",
        "course_id": f"eq.{_course_id(course_id)}",
        "published_by": f"eq.{provider}:{user_id}",
        "order": "created_at.desc,round_id.desc",
        "limit": str(limit),
    })
    if not rounds:
        return {"rounds": []}
    round_ids = [str(row.get("round_id") or "") for row in rounds]
    round_filter = f"in.({','.join(round_ids)})"
    attempts = _get_rows(url, key, "challenge_attempts", {
        "select": "round_id,auth_provider,provider_user_id,student_name,started_at,updated_at,status,hints_used,submission_count,reflection_saved",
        "course_id": f"eq.{_course_id(course_id)}",
        "round_id": round_filter,
        "order": "updated_at.desc,workspace_id.desc",
        "limit": str(limit * 100),
    })
    submissions = _get_rows(url, key, "submissions", {
        "select": "round_id,auth_provider,provider_user_id,submitted_at,total_score,passed_tests,total_tests,submission_outcome",
        "course_id": f"eq.{_course_id(course_id)}",
        "round_id": round_filter,
        "order": "submitted_at.desc,submission_id.desc",
        "limit": str(limit * 100),
    })
    submissions_by_student: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for submission in submissions:
        owner_key = (
            str(submission.get("round_id") or ""),
            str(submission.get("auth_provider") or ""),
            str(submission.get("provider_user_id") or ""),
        )
        submissions_by_student.setdefault(owner_key, []).append(submission)
    attempts_by_round: dict[str, dict[tuple[str, str], dict[str, Any]]] = {}
    for attempt in attempts:
        round_id = str(attempt.get("round_id") or "")
        owner_key = (str(attempt.get("auth_provider") or ""), str(attempt.get("provider_user_id") or ""))
        rows = attempts_by_round.setdefault(round_id, {})
        summary = rows.get(owner_key)
        latest_submission = submissions_by_student.get((round_id, *owner_key), [])
        candidate = {
            "student_name": str(attempt.get("student_name") or "Student"),
            "status": str(attempt.get("status") or "in_progress"),
            "started_at": attempt.get("started_at"),
            "last_activity": attempt.get("updated_at"),
            "hints_used": int(attempt.get("hints_used", 0)),
            "submission_count": int(attempt.get("submission_count", 0)),
            "reflection_saved": bool(attempt.get("reflection_saved", False)),
            "latest_score": latest_submission[0].get("total_score") if latest_submission else None,
            "passed_tests": latest_submission[0].get("passed_tests") if latest_submission else None,
            "total_tests": latest_submission[0].get("total_tests") if latest_submission else None,
            "submission_outcome": latest_submission[0].get("submission_outcome") if latest_submission else None,
        }
        if summary is None or str(candidate["last_activity"] or "") > str(summary["last_activity"] or ""):
            rows[owner_key] = candidate
    result_rounds = []
    for round_row in rounds:
        round_id = str(round_row.get("round_id") or "")
        participants = list(attempts_by_round.get(round_id, {}).values())
        result_rounds.append({
            "round_id": round_id,
            "repo_url": round_row.get("repo_url"),
            "target_file": round_row.get("target_file"),
            "status": round_row.get("status"),
            "created_at": round_row.get("created_at"),
            "opened_at": round_row.get("opened_at"),
            "closed_at": round_row.get("closed_at"),
            "timer_minutes": round_row.get("timer_minutes", 0),
            "chat_messages_per_student": round_row.get("chat_messages_per_student", 5),
            "quota_units_per_student": round_row.get("quota_units_per_student"),
            "participants": participants,
        })
    return {"rounds": result_rounds}