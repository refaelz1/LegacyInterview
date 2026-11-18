"""Server-only operations for atomically metered shared-round LLM usage."""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID, uuid4


class LLMQuotaStoreError(RuntimeError):
    pass


def _configuration() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_SECRET_KEY", "").strip() or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip()
    if not url or not key or not url.startswith("https://"):
        raise LLMQuotaStoreError("Round LLM quota storage is not configured")
    return url, key


def _headers(key: str) -> dict[str, str]:
    headers = {"apikey": key, "Accept": "application/json", "Content-Type": "application/json"}
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    return headers


def _request(url: str, key: str, payload: dict[str, Any]) -> dict[str, Any]:
    request = Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers=_headers(key),
        method="POST",
    )
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        exc.close()
        raise LLMQuotaStoreError(f"Round LLM quota service returned HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError) as exc:
        raise LLMQuotaStoreError(f"Round LLM quota service unavailable ({type(exc).__name__})") from None
    except (json.JSONDecodeError, UnicodeDecodeError, TypeError) as exc:
        raise LLMQuotaStoreError(f"Round LLM quota service returned an invalid response ({type(exc).__name__})") from None
    if not isinstance(data, dict):
        raise LLMQuotaStoreError("Round LLM quota service returned an invalid response")
    return data


def reserve_round_llm_quota(
    round_id: str,
    identity: dict[str, str],
    operation_type: str,
    units: int,
    operation_id: str | None = None,
) -> dict[str, Any]:
    try:
        normalized_round_id = str(UUID(round_id))
        normalized_operation_id = str(UUID(operation_id)) if operation_id else str(uuid4())
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMQuotaStoreError("Invalid quota round or operation ID") from exc
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not provider or not user_id or isinstance(units, bool) or units <= 0:
        raise LLMQuotaStoreError("Invalid quota identity or unit amount")
    url, key = _configuration()
    return _request(f"{url}/rest/v1/rpc/reserve_round_llm_quota", key, {
        "p_operation_id": normalized_operation_id,
        "p_round_id": normalized_round_id,
        "p_auth_provider": provider,
        "p_provider_user_id": user_id,
        "p_operation_type": operation_type,
        "p_units": units,
    })


def get_round_llm_quota(round_id: str, identity: dict[str, str]) -> dict[str, Any]:
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMQuotaStoreError("Invalid quota round ID") from exc
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not provider or not user_id:
        raise LLMQuotaStoreError("Invalid quota identity")
    url, key = _configuration()
    headers = _headers(key)
    quota_query = urlencode({
        "select": "units_limit,units_used",
        "round_id": f"eq.{round_id}",
        "auth_provider": f"eq.{provider}",
        "provider_user_id": f"eq.{user_id}",
        "limit": "1",
    })
    quota_request = Request(f"{url}/rest/v1/round_student_quotas?{quota_query}", headers=headers, method="GET")
    try:
        with urlopen(quota_request, timeout=8) as response:
            rows = json.loads(response.read().decode("utf-8"))
        if rows:
            quota = rows[0]
            limit, used = int(quota["units_limit"]), int(quota["units_used"])
        else:
            round_query = urlencode({"select": "quota_units_per_student", "round_id": f"eq.{round_id}", "limit": "1"})
            with urlopen(Request(f"{url}/rest/v1/challenge_rounds?{round_query}", headers=headers, method="GET"), timeout=8) as response:
                round_rows = json.loads(response.read().decode("utf-8"))
            if not round_rows:
                raise LLMQuotaStoreError("Challenge round was not found")
            limit, used = int(round_rows[0]["quota_units_per_student"]), 0
    except HTTPError as exc:
        exc.close()
        raise LLMQuotaStoreError(f"Round LLM quota service returned HTTP {exc.code}") from None
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, LLMQuotaStoreError):
            raise
        raise LLMQuotaStoreError(f"Round LLM quota service unavailable ({type(exc).__name__})") from None
    return {"round_id": round_id, "units_limit": limit, "units_used": used, "units_remaining": max(0, limit - used)}


def claim_submission_score_review(
    submission_id: str,
    identity: dict[str, str],
    operation_id: str,
) -> dict[str, Any]:
    try:
        normalized_operation_id = str(UUID(operation_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise LLMQuotaStoreError("Invalid score-review operation ID") from exc
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not submission_id or len(submission_id) > 80 or not provider or not user_id:
        raise LLMQuotaStoreError("Invalid score-review identity or submission ID")
    url, key = _configuration()
    return _request(f"{url}/rest/v1/rpc/claim_submission_score_review", key, {
        "p_submission_id": submission_id,
        "p_auth_provider": provider,
        "p_provider_user_id": user_id,
        "p_operation_id": normalized_operation_id,
    })


def complete_submission_score_review(
    submission_id: str,
    identity: dict[str, str],
    score: int,
    explanation: str,
) -> dict[str, Any]:
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not submission_id or len(submission_id) > 80 or not provider or not user_id:
        raise LLMQuotaStoreError("Invalid score-review identity or submission ID")
    url, key = _configuration()
    return _request(f"{url}/rest/v1/rpc/complete_submission_score_review", key, {
        "p_submission_id": submission_id,
        "p_auth_provider": provider,
        "p_provider_user_id": user_id,
        "p_score": max(0, min(100, int(score))),
        "p_explanation": str(explanation)[:12000],
    })


def fail_submission_score_review(
    submission_id: str,
    identity: dict[str, str],
    error_code: str,
) -> dict[str, Any]:
    provider = str(identity.get("provider") or "").strip()
    user_id = str(identity.get("user_id") or "").strip()
    if not submission_id or len(submission_id) > 80 or not provider or not user_id:
        raise LLMQuotaStoreError("Invalid score-review identity or submission ID")
    url, key = _configuration()
    return _request(f"{url}/rest/v1/rpc/fail_submission_score_review", key, {
        "p_submission_id": submission_id,
        "p_auth_provider": provider,
        "p_provider_user_id": user_id,
        "p_error_code": str(error_code)[:80],
    })