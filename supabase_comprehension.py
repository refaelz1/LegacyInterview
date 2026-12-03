"""Owner-scoped comprehension question and grade storage."""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID

from supabase_challenge_rounds import ChallengeRoundStoreError, _configuration, _headers


class ComprehensionStoreError(RuntimeError):
    pass


def _request(table: str, query: dict[str, str], *, data: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    try:
        url, key = _configuration()
        request = Request(
            f"{url}/rest/v1/{table}?{urlencode(query)}",
            data=json.dumps(data).encode("utf-8") if data is not None else None,
            headers=_headers(key, "application/json", prefer="return=representation" if data is not None else None),
            method="PATCH" if data is not None else "GET",
        )
        with urlopen(request, timeout=12) as response:
            rows = json.loads(response.read().decode("utf-8"))
        if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
            raise ComprehensionStoreError("Invalid comprehension storage response")
        return rows
    except HTTPError as exc:
        exc.close()
        raise ComprehensionStoreError("Comprehension storage unavailable") from None
    except (ChallengeRoundStoreError, URLError, TimeoutError, OSError, ValueError, UnicodeDecodeError) as exc:
        raise ComprehensionStoreError("Comprehension storage unavailable") from exc


def _owner_filter(submission_id: str, identity: dict[str, str], course_id: str) -> dict[str, str]:
    if not re.fullmatch(r"\d{8}_\d{6}_\d{6}", submission_id) or not identity.get("provider") or not identity.get("user_id") or not course_id:
        raise ComprehensionStoreError("Invalid submission identity")
    return {
        "submission_id": f"eq.{submission_id}", "auth_provider": f"eq.{identity['provider']}",
        "provider_user_id": f"eq.{identity['user_id']}", "course_id": f"eq.{course_id}",
    }


def get_submission_comprehension(submission_id: str, identity: dict[str, str], course_id: str) -> dict[str, Any] | None:
    rows = _request("submissions", {
        **_owner_filter(submission_id, identity, course_id),
        "select": "round_id,comprehension_answer,comprehension_grade", "limit": "1",
    })
    if not rows:
        return None
    submission = rows[0]
    if not submission.get("round_id"):
        return {"status": "not_applicable"}
    try:
        round_id = str(UUID(str(submission["round_id"])))
    except ValueError as exc:
        raise ComprehensionStoreError("Invalid stored round ID") from exc
    rounds = _request("challenge_rounds", {
        "select": "comprehension_question,comprehension_model_answer", "round_id": f"eq.{round_id}",
        "course_id": f"eq.{course_id}", "limit": "1",
    })
    if not rounds:
        raise ComprehensionStoreError("Round metadata unavailable")
    question, model_answer = rounds[0].get("comprehension_question"), rounds[0].get("comprehension_model_answer")
    if not question and not model_answer:
        return {"status": "legacy"}
    if not isinstance(question, str) or not question.strip() or not isinstance(model_answer, str) or not model_answer.strip():
        raise ComprehensionStoreError("Incomplete round comprehension metadata")
    return {
        "status": "completed" if submission.get("comprehension_grade") is not None else "pending",
        "question": question, "model_answer": model_answer,
        "answer": submission.get("comprehension_answer"), "grade": submission.get("comprehension_grade"),
    }


def save_comprehension_answer(submission_id: str, identity: dict[str, str], course_id: str, answer: str) -> bool:
    rows = _request("submissions", {
        **_owner_filter(submission_id, identity, course_id),
        "comprehension_grade": "is.null", "select": "submission_id",
    }, data={"comprehension_answer": answer})
    return len(rows) == 1


def save_comprehension_grade(submission_id: str, identity: dict[str, str], course_id: str, answer: str, grade: int) -> bool:
    rows = _request("submissions", {
        **_owner_filter(submission_id, identity, course_id),
        "comprehension_grade": "is.null", "comprehension_answer": f"eq.{answer}",
        "select": "submission_id",
    }, data={"comprehension_grade": grade,
             "comprehension_graded_at": datetime.now(timezone.utc).isoformat()})
    return len(rows) == 1