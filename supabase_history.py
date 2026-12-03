"""Owner-scoped summary queries for student attempt history."""

from __future__ import annotations

import json
import os
import re
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID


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


def _get_all_rows(url: str, key: str, table: str, query: dict[str, str]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    page_size = 1000
    while True:
        page = _get_rows(url, key, table, {**query, "limit": str(page_size), "offset": str(len(rows))})
        rows.extend(page)
        if not page:
            return rows


def _authorized_round(url: str, key: str, identity: dict[str, str], round_id: str, course: str, is_admin: bool) -> bool:
    if not identity.get("provider") or not identity.get("user_id"):
        return False
    rows = _get_rows(url, key, "challenge_rounds", {
        "select": "round_id,published_by", "course_id": f"eq.{course}",
        "round_id": f"eq.{round_id}", "limit": "1",
    })
    return bool(rows and (is_admin or rows[0].get("published_by") == f"{identity['provider']}:{identity['user_id']}"))


def _submission_id(submission_id: str) -> str:
    if not re.fullmatch(r"\d{8}_\d{6}_\d{6}", submission_id):
        raise HistoryStoreError("Invalid submission ID")
    return submission_id


def get_feedback(submission_id: str, identity: dict[str, str], course_id: str, *, instructor: bool = False, is_admin: bool = False) -> dict[str, Any] | None:
    _submission_id(submission_id)
    configured = _configuration()
    if configured is None:
        raise HistoryStoreError("Feedback requires persistent storage")
    url, key = configured
    query = {"select": "submission_id,round_id", "submission_id": f"eq.{submission_id}",
             "course_id": f"eq.{_course_id(course_id)}", "limit": "1"}
    if not instructor:
        if not identity.get("provider") or not identity.get("user_id"):
            return None
        query.update({"auth_provider": f"eq.{identity['provider']}", "provider_user_id": f"eq.{identity['user_id']}"})
    submissions = _get_rows(url, key, "submissions", query)
    if not submissions:
        return None
    if instructor:
        try:
            round_id = str(UUID(str(submissions[0].get("round_id") or "")))
        except ValueError:
            return None
        if not _authorized_round(url, key, identity, round_id, _course_id(course_id), is_admin):
            return None
    rows = _get_rows(url, key, "submission_instructor_feedback", {
        "select": "feedback,updated_at", "submission_id": f"eq.{submission_id}", "limit": "1",
    })
    return rows[0] if rows else {"feedback": None, "updated_at": None}


def save_feedback(submission_id: str, identity: dict[str, str], course_id: str, feedback: str, *, is_admin: bool = False) -> dict[str, Any] | None:
    if get_feedback(submission_id, identity, course_id, instructor=True, is_admin=is_admin) is None:
        return None
    configured = _configuration()
    if configured is None:
        raise HistoryStoreError("Feedback requires persistent storage")
    url, key = configured
    value = {"submission_id": submission_id, "feedback": feedback,
             "updated_at": datetime.now(timezone.utc).isoformat(),
             "updated_by": f"{identity['provider']}:{identity['user_id']}"}
    headers = {**_headers(key), "Content-Type": "application/json", "Prefer": "resolution=merge-duplicates,return=representation"}
    request = Request(f"{url}/rest/v1/submission_instructor_feedback?on_conflict=submission_id",
                      data=json.dumps(value).encode("utf-8"), headers=headers, method="POST")
    try:
        with urlopen(request, timeout=8) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        exc.close()
        raise HistoryStoreError("Feedback storage unavailable") from None
    except (TimeoutError, URLError, OSError, ValueError, UnicodeDecodeError) as exc:
        raise HistoryStoreError("Feedback storage unavailable") from exc
    if not isinstance(rows, list) or len(rows) != 1 or not isinstance(rows[0], dict):
        raise HistoryStoreError("Invalid feedback storage response")
    return {"feedback": rows[0].get("feedback"), "updated_at": rows[0].get("updated_at")}


def get_round_export(identity: dict[str, str], round_id: str, course_id: str, *, is_admin: bool = False) -> dict[str, Any] | None:
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HistoryStoreError("Invalid round ID") from exc
    configured = _configuration()
    if configured is None:
        raise HistoryStoreError("Export requires persistent storage")
    url, key = configured
    course = _course_id(course_id)
    if not _authorized_round(url, key, identity, round_id, course, is_admin):
        return None
    filters = {"course_id": f"eq.{course}", "round_id": f"eq.{round_id}"}
    attempts = _get_all_rows(url, key, "challenge_attempts", {
        **filters, "select": "workspace_id,student_name,auth_provider,provider_user_id,started_at,updated_at,status,hints_used,submission_count,reflection_saved,repo_url,target_file,chat_messages_used:payload->>chat_messages_used,public_test_runs:payload->public_test_runs,public_test_history_complete:payload->public_test_history_complete,attempt_chat_history:payload->chat_log,attempt_hint_history:payload->hint_log,last_public_test_result:payload->last_public_test_result",
        "order": "workspace_id.asc",
    })
    submissions = _get_all_rows(url, key, "submissions", {
        **filters, "select": "submission_id,workspace_id,student_name,auth_provider,provider_user_id,submitted_at,attempt_number,hints_used,total_score,llm_score,passed_tests,total_tests,submission_outcome,comprehension_answer,comprehension_grade,comprehension_graded_at,deadline:payload->submission->>deadline,is_late:payload->submission->is_late,student_diff:payload->submission->>student_diff,confidence:payload->submission->self_assessment->>confidence,known_limitations:payload->submission->self_assessment->>known_limitations,self_assessment:payload->submission->self_assessment,submission_chat_history:payload->submission->chat_history,submission_hint_history:payload->submission->hint_history,understanding_rating:payload->submission->post_submit_reflection->>understanding_rating,independent_fix_rating:payload->submission->post_submit_reflection->>independent_fix_rating,core_bug_explanation:payload->submission->post_submit_reflection->>core_bug_explanation,reflection_submitted_at:payload->submission->>reflection_submitted_at,test_score:payload->scoring->>test_score,hint_penalty:payload->scoring->>hint_penalty,scope_penalty:payload->scoring->>scope_penalty,public_passed:payload->tests->>public_passed,public_total:payload->tests->>public_total,secret_passed:payload->tests->>secret_passed,secret_total:payload->tests->>secret_total",
        "order": "submission_id.asc",
    })
    feedback = []
    for start in range(0, len(submissions), 100):
        ids = [_submission_id(str(row.get("submission_id") or "")) for row in submissions[start:start + 100]]
        feedback.extend(_get_all_rows(url, key, "submission_instructor_feedback", {
            "select": "submission_id,feedback,updated_at", "submission_id": f"in.({','.join(ids)})", "order": "submission_id.asc",
        }))
    return {"attempts": attempts, "submissions": submissions, "feedback": feedback}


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
        "select": "submission_id,submitted_at,workspace_id,repo_url,target_file,attempt_number,total_score,passed_tests,total_tests,submission_outcome,comprehension_grade,deadline:payload->submission->>deadline,is_late:payload->submission->is_late",
        "order": "submitted_at.desc,submission_id.desc",
    })
    return {"attempts": attempts, "submissions": submissions}


def get_instructor_dashboard(
    identity: dict[str, str], limit: int = 100, course_id: str | None = None,
    include_all_private: bool = False,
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
        "select": "round_id,repo_url,target_file,status,created_at,opened_at,closed_at,timer_minutes,chat_messages_per_student,visibility,published_by",
        "course_id": f"eq.{_course_id(course_id)}",
        "published_by": f"eq.{provider}:{user_id}",
        "visibility": "eq.private",
        "order": "created_at.desc,round_id.desc",
        "limit": str(limit),
    })
    if include_all_private:
        private_rounds = _get_rows(url, key, "challenge_rounds", {
            "select": "round_id,repo_url,target_file,status,created_at,opened_at,closed_at,timer_minutes,chat_messages_per_student,visibility,published_by",
            "course_id": f"eq.{_course_id(course_id)}",
            "visibility": "eq.private",
            "order": "created_at.desc,round_id.desc",
            "limit": str(limit),
        })
        seen_rounds = {str(row.get("round_id")) for row in rounds}
        rounds.extend(row for row in private_rounds if str(row.get("round_id")) not in seen_rounds)
        rounds.sort(key=lambda row: (str(row.get("created_at") or ""), str(row.get("round_id") or "")), reverse=True)
        rounds = rounds[:limit]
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
        "select": "round_id,auth_provider,provider_user_id,submitted_at,total_score,passed_tests,total_tests,submission_outcome,comprehension_grade,deadline:payload->submission->>deadline,is_late:payload->submission->is_late",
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
            "comprehension_grade": latest_submission[0].get("comprehension_grade") if latest_submission else None,
            "passed_tests": latest_submission[0].get("passed_tests") if latest_submission else None,
            "total_tests": latest_submission[0].get("total_tests") if latest_submission else None,
            "submission_outcome": latest_submission[0].get("submission_outcome") if latest_submission else None,
            "submitted_at": latest_submission[0].get("submitted_at") if latest_submission else None,
            "deadline": latest_submission[0].get("deadline") if latest_submission else None,
            "is_late": latest_submission[0].get("is_late") if latest_submission else None,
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
            "visibility": round_row.get("visibility"),
            "can_manage": round_row.get("published_by") == f"{provider}:{user_id}",
            "participants": participants,
        })
    return {"rounds": result_rounds}


def get_instructor_round_attempts(
    identity: dict[str, str], round_id: str, course_id: str | None = None,
    *, is_admin: bool = False, offset: int = 0, limit: int = 20,
) -> dict[str, Any] | None:
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise HistoryStoreError("Invalid challenge round ID") from exc
    if not provider or not user_id or isinstance(offset, bool) or offset < 0 or not 1 <= limit <= 100:
        raise HistoryStoreError("Invalid instructor identity or page")
    configured = _configuration()
    if configured is None:
        raise HistoryStoreError("Instructor dashboard requires persistent course storage")
    url, key = configured
    course = _course_id(course_id)
    rounds = _get_rows(url, key, "challenge_rounds", {
        "select": "round_id,published_by,visibility", "round_id": f"eq.{round_id}",
        "course_id": f"eq.{course}", "limit": "1",
    })
    if not rounds or rounds[0].get("visibility") != "private":
        return None
    if not is_admin and rounds[0].get("published_by") != f"{provider}:{user_id}":
        return None

    attempts = _get_rows(url, key, "challenge_attempts", {
        "select": "workspace_id,student_name,status,started_at,updated_at,hints_used,public_test_runs:payload->public_test_runs,public_test_history_complete:payload->public_test_history_complete,chat_log:payload->chat_log",
        "course_id": f"eq.{course}", "round_id": f"eq.{round_id}",
        "order": "started_at.desc,workspace_id.desc", "offset": str(offset), "limit": str(limit + 1),
    })
    has_more = len(attempts) > limit
    attempts = attempts[:limit]
    workspace_ids = []
    for attempt in attempts:
        try:
            workspace_ids.append(str(UUID(str(attempt.get("workspace_id") or ""))))
        except ValueError as exc:
            raise HistoryStoreError("Invalid stored attempt ID") from exc
    submissions = []
    if workspace_ids:
        submissions = _get_all_rows(url, key, "submissions", {
            "select": "submission_id,workspace_id,submitted_at,total_score,passed_tests,total_tests,submission_outcome,comprehension_grade,comprehension_answer,deadline:payload->submission->>deadline,is_late:payload->submission->is_late,public_passed:payload->tests->>public_passed,public_total:payload->tests->>public_total,secret_passed:payload->tests->>secret_passed,secret_total:payload->tests->>secret_total,student_diff:payload->submission->>student_diff,self_assessment:payload->submission->self_assessment",
            "course_id": f"eq.{course}", "round_id": f"eq.{round_id}",
            "workspace_id": f"in.({','.join(workspace_ids)})",
            "order": "submitted_at.desc,submission_id.desc",
        })
    submissions_by_workspace: dict[str, list[dict[str, Any]]] = {}
    for submission in submissions:
        assessment = submission.get("self_assessment")
        assessment = assessment if isinstance(assessment, dict) else {}
        summary = {name: submission.get(name) for name in (
            "submission_id", "submitted_at", "deadline", "is_late", "total_score", "passed_tests", "total_tests", "submission_outcome", "comprehension_grade", "comprehension_answer",
        )}
        for name in ("public_passed", "public_total", "secret_passed", "secret_total"):
            value = submission.get(name)
            try:
                summary[name] = int(value) if value is not None else None
            except (TypeError, ValueError):
                summary[name] = None
        summary["student_diff"] = str(submission.get("student_diff") or "")
        summary["self_assessment"] = {name: assessment[name] for name in ("confidence", "known_limitations") if name in assessment}
        submissions_by_workspace.setdefault(str(submission.get("workspace_id") or ""), []).append(summary)
    result_attempts = []
    for attempt, workspace_id in zip(attempts, workspace_ids):
        messages = attempt.get("chat_log")
        messages = messages if isinstance(messages, list) else None
        runs = attempt.get("public_test_runs")
        runs = [
            {name: run.get(name) for name in ("ran_at", "passed", "total")}
            for run in runs if isinstance(run, dict)
        ] if isinstance(runs, list) else None
        own_submissions = submissions_by_workspace.get(workspace_id, [])
        result_attempts.append({
            "workspace_id": workspace_id,
            "student_name": str(attempt.get("student_name") or "Student"),
            "status": str(attempt.get("status") or "in_progress"),
            "started_at": attempt.get("started_at"), "updated_at": attempt.get("updated_at"),
            "submitted_at": own_submissions[0].get("submitted_at") if own_submissions else None,
            "hints_used": int(attempt.get("hints_used") or 0),
            "public_test_runs": runs,
            "public_test_history_complete": attempt.get("public_test_history_complete") is True,
            "chat_log": [
                {"question": str(message.get("question") or ""), "response": str(message.get("response") or ""),
                 "gave_hint": bool(message.get("gave_hint")), "hint_summary": str(message.get("hint_summary") or "")}
                for message in messages if isinstance(message, dict)
            ] if messages is not None else None,
            "submissions": own_submissions,
        })
    return {"attempts": result_attempts, "has_more": has_more, "next_offset": offset + limit if has_more else None}