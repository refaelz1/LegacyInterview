"""Persist shared challenge rounds in a private Supabase Storage bucket."""

from __future__ import annotations

import json
import os
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import UUID


TABLE_NAME = "challenge_rounds"
BUCKET_NAME = "challenge-rounds"
MAX_BUNDLE_BYTES = 45 * 1024 * 1024


class ChallengeRoundStoreError(RuntimeError):
    pass


def _configuration() -> tuple[str, str]:
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = (os.getenv("SUPABASE_SECRET_KEY", "").strip()
           or os.getenv("SUPABASE_SERVICE_ROLE_KEY", "").strip())
    if not url or not key:
        raise ChallengeRoundStoreError("Supabase round storage is not configured")
    if not url.startswith("https://"):
        raise ChallengeRoundStoreError("Supabase round storage requires an HTTPS URL")
    return url, key


def _headers(key: str, content_type: str, *, prefer: str | None = None) -> dict[str, str]:
    headers = {
        "apikey": key,
        "Accept": "application/json",
        "Content-Type": content_type,
    }
    if key.startswith("eyJ"):
        headers["Authorization"] = f"Bearer {key}"
    if prefer:
        headers["Prefer"] = prefer
    return headers


def _safe_http_error(exc: HTTPError, operation: str) -> ChallengeRoundStoreError:
    exc.close()
    if exc.code in (401, 403):
        return ChallengeRoundStoreError(f"Supabase rejected {operation} (HTTP {exc.code})")
    if exc.code == 404:
        return ChallengeRoundStoreError(f"Supabase round table or storage bucket is missing (HTTP 404)")
    if exc.code == 413:
        return ChallengeRoundStoreError("Challenge round bundle exceeds the Supabase upload limit")
    return ChallengeRoundStoreError(f"Supabase {operation} failed (HTTP {exc.code})")


def save_challenge_round(
    manifest: dict[str, Any],
    archive: bytes,
    published_by: str = "",
    course_id: str = "local",
) -> None:
    """Upload a private bundle, then publish its metadata row."""
    url, key = _configuration()
    try:
        round_id = str(UUID(str(manifest.get("round_id", ""))))
    except ValueError as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    if not isinstance(archive, bytes) or not archive or len(archive) > MAX_BUNDLE_BYTES:
        raise ChallengeRoundStoreError("Challenge round bundle is empty or exceeds 45 MiB")
    quota_units = manifest.get("quota_units_per_student", 20)
    if isinstance(quota_units, bool) or not isinstance(quota_units, int) or not 0 <= quota_units <= 102:
        raise ChallengeRoundStoreError("Internal round budget must be an integer between 0 and 102")
    chat_limit = manifest.get("chat_messages_per_student", 5)
    if isinstance(chat_limit, bool) or not isinstance(chat_limit, int) or not 0 <= chat_limit <= 100:
        raise ChallengeRoundStoreError("Round chat message limit must be an integer between 0 and 100")
    storage_path = f"rounds/{round_id}.zip"
    object_url = f"{url}/storage/v1/object/{BUCKET_NAME}/{storage_path}"
    uploaded = False
    try:
        with urlopen(Request(
            object_url,
            data=archive,
            headers={**_headers(key, "application/zip"), "x-upsert": "false"},
            method="POST",
        ), timeout=30):
            uploaded = True

        row = {
            "round_id": round_id,
            "course_id": course_id,
            "repo_url": manifest["github_url"],
            "target_file": manifest["target_file"],
            "artifact_hash": manifest["artifact_hash"],
            "tests_hash": manifest["tests_hash"],
            "timer_minutes": int(manifest.get("timer_minutes", 0)),
            "chat_messages_per_student": chat_limit,
            "visibility": manifest.get("visibility", "private") if manifest.get("visibility") in {"private", "public"} else "private",
            "quota_units_per_student": quota_units,
            "status": "open" if manifest.get("visibility") == "public" else "prepared",
            "published_by": published_by,
            "storage_path": storage_path,
        }
        query = urlencode({"on_conflict": "round_id"})
        with urlopen(Request(
            f"{url}/rest/v1/{TABLE_NAME}?{query}",
            data=json.dumps(row).encode("utf-8"),
            headers=_headers(key, "application/json", prefer="resolution=merge-duplicates,return=minimal"),
            method="POST",
        ), timeout=12):
            return
    except HTTPError as exc:
        error = _safe_http_error(exc, "round publication")
    except (TimeoutError, URLError, OSError, KeyError, TypeError, ValueError) as exc:
        error = ChallengeRoundStoreError(f"Supabase round publication failed ({type(exc).__name__})")

    if uploaded:
        try:
            with urlopen(Request(
                object_url,
                headers=_headers(key, "application/json"),
                method="DELETE",
            ), timeout=8):
                pass
        except (HTTPError, TimeoutError, URLError, OSError):
            pass
    raise error


def load_challenge_round(round_id: str, course_id: str = "local") -> tuple[dict[str, Any], bytes] | None:
    """Fetch round metadata and its private bundle by share code."""
    url, key = _configuration()
    try:
        round_id = str(UUID(round_id))
    except ValueError as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    query = urlencode({
        "select": "round_id,repo_url,target_file,artifact_hash,tests_hash,timer_minutes,chat_messages_per_student,storage_path,status,published_by,quota_units_per_student",
        "round_id": f"eq.{round_id}",
        "course_id": f"eq.{course_id}",
        "limit": "1",
    })
    try:
        with urlopen(Request(
            f"{url}/rest/v1/{TABLE_NAME}?{query}",
            headers=_headers(key, "application/json"),
            method="GET",
        ), timeout=12) as response:
            rows = json.loads(response.read().decode("utf-8"))
        if not rows:
            return None
        row = rows[0]
        expected_path = f"rounds/{round_id}.zip"
        if row.get("round_id") != round_id or row.get("storage_path") != expected_path:
            raise ChallengeRoundStoreError("Supabase returned invalid round metadata")
        with urlopen(Request(
            f"{url}/storage/v1/object/{BUCKET_NAME}/{expected_path}",
            headers=_headers(key, "application/zip"),
            method="GET",
        ), timeout=30) as response:
            archive = response.read()
    except HTTPError as exc:
        raise _safe_http_error(exc, "round lookup") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, IndexError, TypeError) as exc:
        raise ChallengeRoundStoreError(f"Supabase round lookup failed ({type(exc).__name__})") from exc

    manifest = {
        "round_id": row["round_id"],
        "course_id": row.get("course_id", course_id),
        "github_url": row["repo_url"],
        "target_file": row["target_file"],
        "artifact_hash": row["artifact_hash"],
        "tests_hash": row["tests_hash"],
        "timer_minutes": int(row["timer_minutes"]),
        "chat_messages_per_student": int(row.get("chat_messages_per_student", 5)),
        "visibility": row.get("visibility", "private"),
        "status": row.get("status", "prepared"),
        "published_by": row.get("published_by"),
        "quota_units_per_student": int(row.get("quota_units_per_student", 20)),
    }
    return manifest, archive


def update_challenge_round_settings(
    round_id: str,
    course_id: str,
    publisher: str,
    *,
    time_limit_enabled: bool,
    timer_minutes: int,
    chat_messages_per_student: int,
    visibility: str = "private",
) -> dict[str, Any] | None:
    """Update settings only while the creator's round is still prepared."""
    url, key = _configuration()
    try:
        safe_round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    if not publisher or not isinstance(time_limit_enabled, bool):
        raise ChallengeRoundStoreError("Invalid challenge round settings")
    for value, label, maximum in (
        (timer_minutes, "Timer", 120),
        (chat_messages_per_student, "Chat message limit", 100),
    ):
        if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= maximum:
            raise ChallengeRoundStoreError(f"{label} is outside the allowed range")

    query = urlencode({
        "round_id": f"eq.{safe_round_id}",
        "course_id": f"eq.{course_id}",
        "published_by": f"eq.{publisher}",
        "status": "eq.prepared",
        "select": "round_id,timer_minutes,chat_messages_per_student,status",
    })
    payload = {
        "timer_minutes": timer_minutes if time_limit_enabled else 0,
        "chat_messages_per_student": chat_messages_per_student,
        "quota_units_per_student": chat_messages_per_student + 2,
    }
    try:
        with urlopen(Request(
            f"{url}/rest/v1/{TABLE_NAME}?{query}",
            data=json.dumps(payload).encode("utf-8"),
            headers=_headers(key, "application/json", prefer="return=representation"),
            method="PATCH",
        ), timeout=12) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise _safe_http_error(exc, "round settings update") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ChallengeRoundStoreError(f"Supabase round settings update failed ({type(exc).__name__})") from exc
    if not isinstance(rows, list) or not rows:
        return None
    if len(rows) != 1 or not isinstance(rows[0], dict):
        raise ChallengeRoundStoreError("Supabase returned invalid round settings")
    return rows[0]


def get_public_challenge_rounds(course_id: str = "local") -> list[dict[str, Any]]:
    url, key = _configuration()
    query = urlencode({
        "select": "round_id,repo_url,target_file,status,created_at,opened_at,closed_at,timer_minutes,chat_messages_per_student,published_by",
        "course_id": f"eq.{course_id}",
        "visibility": "eq.public",
        "status": "eq.open",
        "order": "opened_at.desc,created_at.desc",
    })
    try:
        with urlopen(Request(
            f"{url}/rest/v1/{TABLE_NAME}?{query}",
            headers=_headers(key, "application/json"),
            method="GET",
        ), timeout=12) as response:
            rounds = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise _safe_http_error(exc, "public challenge catalog lookup") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ChallengeRoundStoreError(f"Public challenge catalog lookup failed ({type(exc).__name__})") from exc
    if not isinstance(rounds, list):
        raise ChallengeRoundStoreError("Supabase returned an invalid public challenge catalog")
    if not rounds:
        return []

    round_ids = [str(row.get("round_id") or "") for row in rounds if row.get("round_id")]
    latest_scores: dict[str, dict[str, int]] = {}
    if round_ids:
        submissions_query = urlencode({
            "select": "submission_id,round_id,auth_provider,provider_user_id,total_score,submitted_at",
            "round_id": f"in.({','.join(round_ids)})",
            "limit": "1000",
            "order": "submitted_at.desc,submission_id.desc",
        })
        try:
            with urlopen(Request(
                f"{url}/rest/v1/submissions?{submissions_query}",
                headers=_headers(key, "application/json"),
                method="GET",
            ), timeout=12) as response:
                submissions = json.loads(response.read().decode("utf-8"))
        except HTTPError as exc:
            raise _safe_http_error(exc, "public challenge score lookup") from exc
        except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
            raise ChallengeRoundStoreError(f"Public challenge score lookup failed ({type(exc).__name__})") from exc
        if isinstance(submissions, list):
            for submission in submissions:
                round_id = str(submission.get("round_id") or "")
                provider = str(submission.get("auth_provider") or "")
                user_id = str(submission.get("provider_user_id") or "")
                score = submission.get("total_score")
                if not round_id or not provider or not user_id or isinstance(score, bool):
                    continue
                if not isinstance(score, (int, float)):
                    continue
                participant_key = f"{provider}:{user_id}"
                latest_scores.setdefault(round_id, {}).setdefault(participant_key, int(score))

    catalog = []
    for row in rounds:
        round_id = str(row.get("round_id") or "")
        scores = list(latest_scores.get(round_id, {}).values())
        catalog.append({
            "round_id": round_id,
            "repo_url": row.get("repo_url"),
            "target_file": row.get("target_file"),
            "status": row.get("status"),
            "created_at": row.get("created_at"),
            "opened_at": row.get("opened_at"),
            "timer_minutes": int(row.get("timer_minutes", 0)),
            "chat_messages_per_student": int(row.get("chat_messages_per_student", 5)),
            "published_by": row.get("published_by"),
            "participant_count": len(scores),
            "submission_count": len(scores),
            "average_score": round(sum(scores) / len(scores), 1) if scores else None,
        })
    return catalog


def claim_public_challenge_submission(
    round_id: str,
    identity: dict[str, str],
    submission_id: str,
) -> dict[str, Any]:
    url, key = _configuration()
    payload = {
        "p_round_id": str(UUID(round_id)),
        "p_auth_provider": str(identity.get("provider") or ""),
        "p_provider_user_id": str(identity.get("user_id") or ""),
        "p_submission_id": submission_id,
    }
    request = Request(
        f"{url}/rest/v1/rpc/claim_public_challenge_submission",
        data=json.dumps(payload).encode("utf-8"),
        headers=_headers(key, "application/json"),
        method="POST",
    )
    try:
        with urlopen(request, timeout=8) as response:
            data = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise ChallengeRoundStoreError(f"Public submission claim failed ({exc.code})") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ChallengeRoundStoreError(f"Public submission claim unavailable ({type(exc).__name__})") from exc
    if not isinstance(data, dict):
        raise ChallengeRoundStoreError("Public submission claim returned an invalid response")
    return data


def get_challenge_round_publisher(round_id: str, course_id: str = "local") -> str | None:
    """Return the immutable publisher identity for a round without loading its bundle."""
    url, key = _configuration()
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    query = urlencode({
        "select": "published_by",
        "round_id": f"eq.{round_id}",
        "course_id": f"eq.{course_id}",
        "limit": "1",
    })
    try:
        with urlopen(Request(
            f"{url}/rest/v1/{TABLE_NAME}?{query}",
            headers=_headers(key, "application/json"),
            method="GET",
        ), timeout=8) as response:
            rows = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise _safe_http_error(exc, "round publisher lookup") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ChallengeRoundStoreError(f"Supabase round publisher lookup failed ({type(exc).__name__})") from exc
    if not isinstance(rows, list) or any(not isinstance(row, dict) for row in rows):
        raise ChallengeRoundStoreError("Supabase returned invalid round publisher metadata")
    if not rows:
        return None
    publisher = rows[0].get("published_by")
    return str(publisher) if publisher else None


def _rpc(name: str, payload: dict[str, Any]) -> dict[str, Any]:
    url, key = _configuration()
    try:
        with urlopen(Request(
            f"{url}/rest/v1/rpc/{name}",
            data=json.dumps(payload).encode("utf-8"),
            headers=_headers(key, "application/json"),
            method="POST",
        ), timeout=8) as response:
            result = json.loads(response.read().decode("utf-8"))
    except HTTPError as exc:
        raise _safe_http_error(exc, "round state update") from exc
    except (TimeoutError, URLError, OSError, json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ChallengeRoundStoreError(f"Supabase round state update failed ({type(exc).__name__})") from exc
    if not isinstance(result, dict):
        raise ChallengeRoundStoreError("Supabase returned an invalid round state response")
    return result


def transition_challenge_round(
    round_id: str, actor: str, action: str, course_id: str = "local"
) -> dict[str, Any]:
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    if action not in {"open", "close"} or not actor:
        raise ChallengeRoundStoreError("Invalid round transition")
    return _rpc("transition_challenge_round", {
        "p_round_id": round_id,
        "p_course_id": course_id,
        "p_actor": actor,
        "p_action": action,
    })


def admit_challenge_round(
    round_id: str,
    course_id: str,
    auth_provider: str,
    provider_user_id: str,
) -> dict[str, Any]:
    try:
        round_id = str(UUID(round_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ChallengeRoundStoreError("Invalid challenge round ID") from exc
    if not isinstance(auth_provider, str) or not auth_provider.strip() or not isinstance(provider_user_id, str) or not provider_user_id.strip():
        raise ChallengeRoundStoreError("A verified student identity is required for round admission")
    return _rpc("admit_challenge_round", {
        "p_round_id": round_id,
        "p_course_id": course_id,
        "p_auth_provider": auth_provider.strip(),
        "p_provider_user_id": provider_user_id.strip(),
    })