"""Server-only course memberships, access requests, and personal authoring quota."""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen


class CourseAccessStoreError(RuntimeError):
    pass


def _configuration() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SECRET_KEY", "").strip() or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key:
        raise CourseAccessStoreError("Course access storage is not configured")
    if not url.startswith("https://"):
        raise CourseAccessStoreError("Course access storage requires HTTPS")
    return url, key


def _headers(key: str, *, content_type: str | None = None, prefer: str | None = None) -> dict[str, str]:
    headers = {"apikey": key, "Accept": "application/json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    if content_type:
        headers["Content-Type"] = content_type
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _post_json(url: str, key: str, endpoint: str, payload: dict[str, Any]) -> Any:
    request = Request(
        f"{url}{endpoint}",
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=_headers(key, content_type="application/json"),
        method="POST",
    )
    try:
        with urlopen(request, timeout=8) as response:
            body = response.read()
        return json.loads(body.decode("utf-8")) if body else None
    except HTTPError as exc:
        exc.close()
        raise CourseAccessStoreError(f"Course access storage returned HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError, TypeError, ValueError) as exc:
        raise CourseAccessStoreError(f"Course access storage unavailable ({type(exc).__name__})") from None


def _get_rows(url: str, key: str, table: str, query: dict[str, str]) -> list[dict[str, Any]]:
    request = Request(
        f"{url}/rest/v1/{table}?{urlencode(query)}",
        headers=_headers(key),
        method="GET",
    )
    try:
        with urlopen(request, timeout=8) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        exc.close()
        raise CourseAccessStoreError(f"Course access storage returned HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise CourseAccessStoreError(f"Course access storage unavailable ({type(exc).__name__})") from None
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise CourseAccessStoreError("Course access storage returned an invalid response")
    return rows


def _identity(identity: dict[str, str]) -> tuple[str, str]:
    provider = str(identity.get("provider") or "").strip().casefold()
    subject = str(identity.get("user_id") or "").strip()
    if not provider or not subject:
        raise CourseAccessStoreError("A verified provider identity is required")
    return provider, subject


def get_course_role(identity: dict[str, str], course_id: str) -> str | None:
    provider, subject = _identity(identity)
    url, key = _configuration()
    rows = _get_rows(url, key, "course_memberships", {
        "select": "role",
        "course_id": f"eq.{course_id}",
        "auth_provider": f"eq.{provider}",
        "provider_user_id": f"eq.{subject}",
        "limit": "1",
    })
    if not rows:
        return None
    role = rows[0].get("role")
    return role if role in {"admin", "instructor"} else None


def get_access_request(identity: dict[str, str], course_id: str) -> dict[str, Any] | None:
    provider, subject = _identity(identity)
    url, key = _configuration()
    rows = _get_rows(url, key, "course_access_requests", {
        "select": "request_id,status,reason,requested_at,reviewed_at",
        "course_id": f"eq.{course_id}",
        "auth_provider": f"eq.{provider}",
        "provider_user_id": f"eq.{subject}",
        "order": "requested_at.desc",
        "limit": "1",
    })
    return rows[0] if rows else None


def request_course_instructor_access(
    identity: dict[str, str], course_id: str, reason: str = ""
) -> dict[str, Any]:
    provider, subject = _identity(identity)
    clean_reason = reason.strip()
    if len(clean_reason) > 1000:
        raise CourseAccessStoreError("Request reason exceeds 1000 characters")
    url, key = _configuration()
    result = _post_json(url, key, "/rest/v1/rpc/request_course_instructor_access", {
        "p_course_id": course_id,
        "p_auth_provider": provider,
        "p_provider_user_id": subject,
        "p_display_name": str(identity.get("display_name") or identity.get("username") or "Student")[:120],
        "p_reason": clean_reason,
    })
    if not isinstance(result, dict):
        raise CourseAccessStoreError("Course access storage returned an invalid request response")
    return result


def list_pending_course_access_requests(course_id: str, limit: int = 100) -> list[dict[str, Any]]:
    if isinstance(limit, bool) or not 1 <= limit <= 200:
        raise CourseAccessStoreError("Invalid access request page size")
    url, key = _configuration()
    return _get_rows(url, key, "course_access_requests", {
        "select": "request_id,auth_provider,provider_user_id,display_name,reason,requested_at",
        "course_id": f"eq.{course_id}",
        "status": "eq.pending",
        "order": "requested_at.asc",
        "limit": str(limit),
    })


def review_course_access_request(
    request_id: str,
    course_id: str,
    reviewer: dict[str, str],
    decision: str,
) -> dict[str, Any]:
    provider, subject = _identity(reviewer)
    if decision not in {"approved", "rejected"}:
        raise CourseAccessStoreError("Invalid access request decision")
    url, key = _configuration()
    result = _post_json(url, key, "/rest/v1/rpc/review_course_access_request", {
        "p_request_id": request_id,
        "p_course_id": course_id,
        "p_reviewer_provider": provider,
        "p_reviewer_user_id": subject,
        "p_decision": decision,
    })
    if not isinstance(result, dict):
        raise CourseAccessStoreError("Course access storage returned an invalid review response")
    return result


def reserve_personal_challenge_generation(
    operation_id: str,
    identity: dict[str, str],
    course_id: str,
    daily_limit: int,
) -> dict[str, Any]:
    provider, subject = _identity(identity)
    if isinstance(daily_limit, bool) or not 1 <= daily_limit <= 10:
        raise CourseAccessStoreError("Invalid personal challenge daily limit")
    url, key = _configuration()
    result = _post_json(url, key, "/rest/v1/rpc/reserve_personal_challenge_generation", {
        "p_operation_id": operation_id,
        "p_course_id": course_id,
        "p_auth_provider": provider,
        "p_provider_user_id": subject,
        "p_daily_limit": daily_limit,
    })
    if not isinstance(result, dict):
        raise CourseAccessStoreError("Course access storage returned an invalid quota response")
    return result
