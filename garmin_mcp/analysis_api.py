"""Render web service for the static dashboard, calendar sync, and Grok analyses."""

from __future__ import annotations

import base64
import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
import threading
import time
from datetime import UTC, date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo

from cryptography.exceptions import InvalidTag

from garmin_mcp import export_static
from garmin_mcp.dashboard_data import (
    RUN_PLAN_TYPES,
    adaptive_week_proposal,
    is_training_title,
    plan_view,
    week_start,
)

PROJECT_DIR = Path(__file__).resolve().parents[1]
SITE_DIR = Path(os.getenv("RENDER_SITE_DIR", PROJECT_DIR / "render_site")).resolve()
APP_TIMEZONE = ZoneInfo(os.getenv("APP_TIMEZONE", "Europe/Copenhagen"))
ANALYSES_PATH = "render-data/analyses.enc.json"
ANALYSES_AAD = b"dp-dashboard:analyses:v1"
CALENDAR_AAD = b"dp-dashboard:calendar:v1"
BODY_PATH = "render-data/body.enc.json"
BODY_AAD = b"dp-dashboard:body:v1"
MAX_BODY_BYTES = 64 * 1024
CALENDAR_RANGE_BACK_DAYS = 180
CALENDAR_RANGE_FORWARD_DAYS = 365
CALENDAR_CACHE_SECONDS = 10

logger = logging.getLogger(__name__)
_calendar_lock = threading.Lock()
_calendar_cache: dict[str, Any] = {"at": 0.0, "plan": None}
_calendar_write_tokens: dict[str, float] = {}
_write_lock = threading.Lock()


class ApiError(Exception):
    """An expected failure that should be returned as an HTTP error."""

    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def _required_env(name: str) -> str:
    value = os.getenv(name, "").strip()
    if not value:
        raise ApiError(503, f"Server configuration is missing {name}.")
    return value


def _json_request(url: str, *, method: str = "GET", body: dict | None = None,
                  headers: dict[str, str] | None = None) -> tuple[int, dict[str, Any]]:
    request_headers = {"Accept": "application/json", "User-Agent": "garmin-mcp-dashboard"}
    request_headers.update(headers or {})
    data = json.dumps(body).encode("utf-8") if body is not None else None
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    request = Request(url, data=data, headers=request_headers, method=method)
    try:
        with urlopen(request, timeout=20) as response:
            raw = response.read()
            return response.status, json.loads(raw) if raw else {}
    except HTTPError as exc:
        raw = exc.read()
        try:
            payload = json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            payload = {}
        return exc.code, payload
    except (URLError, TimeoutError) as exc:
        raise ApiError(502, "Could not reach an upstream service.") from exc


def _github_headers() -> dict[str, str]:
    token = _required_env("GITHUB_TOKEN")
    return {
        "Authorization": f"Bearer {token}",
        "X-GitHub-Api-Version": "2022-11-28",
    }


def _repo_api(path: str) -> str:
    repo = _required_env("GITHUB_REPOSITORY")
    return f"https://api.github.com/repos/{quote(repo, safe='/')}/{path}"


def _github_get_file(path: str, branch: str) -> tuple[dict[str, Any] | None, str | None]:
    status, response = _json_request(
        _repo_api(f"contents/{quote(path, safe='/')}?{urlencode({'ref': branch})}"),
        headers=_github_headers(),
    )
    if status == 404:
        return None, None
    if status != 200:
        raise ApiError(502, "Could not read the encrypted analysis store from GitHub.")
    try:
        raw = base64.b64decode(response["content"], validate=False)
        return json.loads(raw), response["sha"]
    except (KeyError, ValueError, TypeError, json.JSONDecodeError) as exc:
        raise ApiError(502, "The encrypted analysis store in GitHub is invalid.") from exc


def _ensure_data_branch() -> str:
    branch = os.getenv("GITHUB_DATA_BRANCH", "render-data").strip() or "render-data"
    default = os.getenv("GITHUB_DEFAULT_BRANCH", "main").strip() or "main"
    status, _ref = _json_request(
        _repo_api(f"git/ref/heads/{quote(branch, safe='')}"),
        headers=_github_headers(),
    )
    if status == 200:
        return branch
    if status != 404:
        raise ApiError(502, "Could not verify the GitHub data branch.")
    base_status, base = _json_request(
        _repo_api(f"git/ref/heads/{quote(default, safe='')}"),
        headers=_github_headers(),
    )
    if base_status != 200:
        raise ApiError(502, "Could not find the GitHub source branch.")
    create_status, _created = _json_request(
        _repo_api("git/refs"),
        method="POST",
        body={"ref": f"refs/heads/{branch}", "sha": base["object"]["sha"]},
        headers=_github_headers(),
    )
    if create_status not in (201, 422):
        raise ApiError(502, "Could not create the GitHub data branch.")
    return branch


def _github_put_file(doc: dict[str, Any], branch: str, sha: str | None, path: str = ANALYSES_PATH,
                     message: str = "Update encrypted Garmin run analyses") -> None:
    body: dict[str, Any] = {
        "message": message,
        "content": base64.b64encode(
            json.dumps(doc, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).decode("ascii"),
        "branch": branch,
    }
    if sha:
        body["sha"] = sha
    status, _response = _json_request(
        _repo_api(f"contents/{quote(path, safe='/')}"),
        method="PUT",
        body=body,
        headers=_github_headers(),
    )
    if status not in (200, 201):
        raise ApiError(502, "Could not save the encrypted analysis to GitHub.")


def _site_data_doc() -> dict[str, Any]:
    path = SITE_DIR / "data.enc.json"
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ApiError(503, "The encrypted dashboard snapshot has not been published yet.") from exc


def _password() -> str:
    return _required_env("DASHBOARD_PASSWORD")


def _encrypt_for_site(payload: Any, aad: bytes) -> dict[str, Any]:
    data_doc = _site_data_doc()
    try:
        salt = export_static.unb64(data_doc["salt"])
        iterations = int(data_doc["iterations"])
    except (KeyError, TypeError, ValueError) as exc:
        raise ApiError(503, "The dashboard snapshot has invalid encryption parameters.") from exc
    return export_static.encrypt_json(
        payload,
        _password(),
        salt=salt,
        iterations=iterations,
        aad=aad,
        generatedAt=datetime.now().astimezone().isoformat(timespec="seconds"),
    )


def _empty_analyses_doc() -> dict[str, Any]:
    return _encrypt_for_site({"version": 1, "analyses": []}, ANALYSES_AAD)


def _stored_analyses_doc() -> dict[str, Any]:
    """Analyses live encrypted in the GitHub data branch (survives restarts and deploys).

    If GitHub is unreachable, fall back to the mirror the box pushes with each hourly
    snapshot (render_site/analyses.enc.json), so analyses still show."""
    try:
        branch = _ensure_data_branch()
        doc, _sha = _github_get_file(ANALYSES_PATH, branch)
    except ApiError:
        mirror = _site_analyses_mirror()
        if mirror is not None:
            logger.warning("Analysis store unavailable on GitHub; serving the snapshot mirror")
            return mirror
        raise
    return _rekey_for_site(doc, ANALYSES_AAD) if doc is not None else _empty_analyses_doc()


def _rekey_for_site(doc: dict[str, Any], aad: bytes) -> dict[str, Any]:
    """If the snapshot's salt changed since the doc was written, re-encrypt it so the app's key opens it."""
    try:
        current = _site_data_doc().get("salt")
    except ApiError:
        return doc
    if not current or doc.get("salt") == current:
        return doc
    try:
        payload = export_static.decrypt_json(doc, _password())
    except Exception:  # Wrong password/corrupt doc: hand back unchanged, the client reports it.
        logger.warning("Stored document could not be re-keyed to the current snapshot salt")
        return doc
    logger.info("Re-keyed stored document to the current snapshot salt")
    return _encrypt_for_site(payload, aad)


def _site_analyses_mirror() -> dict[str, Any] | None:
    try:
        doc = json.loads((SITE_DIR / "analyses.enc.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return _rekey_for_site(doc, ANALYSES_AAD) if isinstance(doc, dict) and doc.get("ciphertext") else None


def _validate_analysis(payload: Any) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ApiError(400, "The request body must be a JSON object.")
    activity_id = payload.get("activityId")
    if isinstance(activity_id, bool) or not isinstance(activity_id, int) or activity_id <= 0:
        raise ApiError(400, "activityId must be a positive integer.")
    day = payload.get("date")
    try:
        date.fromisoformat(day)
    except (TypeError, ValueError) as exc:
        raise ApiError(400, "date must use YYYY-MM-DD format.") from exc
    result: dict[str, Any] = {"activityId": activity_id, "date": day}
    for field in ("name", "summary", "wentWell", "toImprove", "formImpact"):
        value = payload.get(field, "")
        if not isinstance(value, str) or len(value) > 8000:
            raise ApiError(400, f"{field} must be text of at most 8000 characters.")
        result[field] = value.strip()
    for field in ("deepDive", "currentForm", "physiology", "goalImpact"):
        if field not in payload:
            continue
        value = payload[field]
        if not isinstance(value, str) or len(value) > 8000:
            raise ApiError(400, f"{field} must be text of at most 8000 characters.")
        result[field] = value.strip()
    if "conclusion" in payload:
        value = payload["conclusion"]
        if not isinstance(value, str) or len(value) > 500:
            raise ApiError(400, "conclusion must be text of at most 500 characters.")
        result["conclusion"] = value.strip()
    for field, limit in (("plan", 600), ("stravaText", 800)):
        if field not in payload:
            continue
        value = payload[field]
        if not isinstance(value, str) or len(value) > limit:
            raise ApiError(400, f"{field} must be text of at most {limit} characters.")
        result[field] = value.strip()
    if "highlights" in payload:
        items = payload["highlights"]
        if not isinstance(items, list) or len(items) > 8:
            raise ApiError(400, "highlights must be a list of at most 8 items.")
        clean = []
        for item in items:
            if (not isinstance(item, dict) or item.get("type") not in {"good", "improve", "goal"}
                    or not isinstance(item.get("text"), str) or not item["text"].strip() or len(item["text"]) > 400):
                raise ApiError(400, "each highlight needs type good|improve|goal and text (max 400 characters).")
            clean.append({"type": item["type"], "text": item["text"].strip()})
        result["highlights"] = clean
    if "prediction5k" in payload:
        result["prediction5k"] = _validate_prediction(payload["prediction5k"], default_date=day)
    if not result["name"]:
        raise ApiError(400, "name must not be empty.")
    result["updatedAt"] = datetime.now().astimezone().isoformat(timespec="seconds")
    return result


def _validate_prediction(item: Any, default_date: str | None = None) -> dict[str, Any]:
    """Grok 5 km prediction: seconds with a low-high range, short Danish rationale and date."""
    if not isinstance(item, dict):
        raise ApiError(400, "prediction5k must be an object.")
    out: dict[str, Any] = {}
    for key in ("seconds", "low", "high"):
        value = item.get(key)
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not 840 <= value <= 1800:
            raise ApiError(400, f"prediction5k.{key} must be seconds between 840 and 1800.")
        out[key] = round(float(value), 1)
    if not out["low"] <= out["seconds"] <= out["high"]:
        raise ApiError(400, "prediction5k must satisfy low <= seconds <= high.")
    try:
        out["date"] = date.fromisoformat(str(item.get("date") or default_date)).isoformat()
    except ValueError as exc:
        raise ApiError(400, "prediction5k.date must use YYYY-MM-DD format.") from exc
    rationale = item.get("rationale", "")
    if not isinstance(rationale, str) or len(rationale) > 600:
        raise ApiError(400, "prediction5k.rationale must be text of at most 600 characters.")
    out["rationale"] = rationale.strip()
    return out


def _load_analyses_payload(doc: dict[str, Any] | None) -> dict[str, Any]:
    if doc is None:
        return {"version": 1, "analyses": []}
    try:
        decoded = export_static.decrypt_json(doc, _password())
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        raise ApiError(503, "The stored analysis could not be decrypted.") from exc
    if not isinstance(decoded, dict) or not isinstance(decoded.get("analyses"), list):
        raise ApiError(503, "The stored analysis document has an invalid format.")
    return decoded


def save_predictions(payload: Any) -> dict[str, Any]:
    """Replace the backfilled Grok 5 km series (points not tied to an analysis)."""
    items = payload.get("predictions5k") if isinstance(payload, dict) else None
    if not isinstance(items, list) or len(items) > 200:
        raise ApiError(400, "predictions5k must be a list of at most 200 items.")
    clean = sorted((_validate_prediction(item) for item in items), key=lambda row: row["date"])
    with _write_lock:
        branch = _ensure_data_branch()
        doc, sha = _github_get_file(ANALYSES_PATH, branch)
        decoded = _load_analyses_payload(doc)
        decoded["predictions5k"] = clean
        _github_put_file(_encrypt_for_site(decoded, ANALYSES_AAD), branch, sha)
    return {"ok": True, "predictions": len(clean)}


def save_analysis(payload: Any) -> dict[str, Any]:
    if isinstance(payload, dict) and "predictions5k" in payload and "activityId" not in payload:
        return save_predictions(payload)
    row = _validate_analysis(payload)
    with _write_lock:
        branch = _ensure_data_branch()
        doc, sha = _github_get_file(ANALYSES_PATH, branch)
        decoded = _load_analyses_payload(doc)
        analyses = decoded["analyses"]
        analyses = [item for item in analyses if item.get("activityId") != row["activityId"]]
        analyses.append(row)
        analyses.sort(key=lambda item: (item.get("date", ""), item.get("activityId", 0)))
        decoded["analyses"] = analyses
        new_doc = _encrypt_for_site(decoded, ANALYSES_AAD)
        _github_put_file(new_doc, branch, sha)
    return {"ok": True, "activityId": row["activityId"], "updatedAt": row["updatedAt"]}


_SAFE_ERROR_CODES = {"invalid_grant", "invalid_client", "unauthorized_client", "invalid_request",
                     "invalid_scope", "unsupported_grant_type", "access_denied"}


def _google_error_code(exc: HTTPError) -> str | None:
    """Return Google's OAuth error code (e.g. invalid_grant). Never returns secrets or free text."""
    try:
        doc = json.loads(exc.read() or b"{}")
    except (ValueError, OSError):
        return None
    code = doc.get("error") if isinstance(doc, dict) else None
    return code if code in _SAFE_ERROR_CODES else None


_GOOGLE_STATUS: dict[str, Any] = {"lastOk": None, "lastError": None, "errorCode": None, "failingSince": None}


def _google_fingerprint() -> dict[str, Any]:
    """Non-secret identifiers so a wrong/stale env var can be spotted without printing secrets."""
    import hashlib
    token = os.getenv("GOOGLE_REFRESH_TOKEN", "")
    client = os.getenv("GOOGLE_CLIENT_ID", "")
    return {
        "clientIdSuffix": client.split(".")[0][-6:] if client else None,
        "refreshTokenSha256Prefix": hashlib.sha256(token.encode()).hexdigest()[:8] if token else None,
        "refreshTokenLength": len(token),
        "refreshTokenShape": ("refresh (1//…)" if token.strip().startswith("1//") else
                              "ACCESS TOKEN (ya29.…) – wrong value" if token.strip().startswith("ya29.") else
                              "unknown" if token else None),
        "refreshTokenHasWhitespaceOrQuotes": any(c in token for c in " \t\r\n\"'"),
        "hasClientSecret": bool(os.getenv("GOOGLE_CLIENT_SECRET")),
    }


def google_status() -> dict[str, Any]:
    return {**_GOOGLE_STATUS, **_google_fingerprint()}


def _google_note(ok: bool, code: str | None = None) -> None:
    now = datetime.now(APP_TIMEZONE).isoformat(timespec="seconds")
    if ok:
        _GOOGLE_STATUS.update(lastOk=now, errorCode=None, failingSince=None)
    else:
        if not _GOOGLE_STATUS.get("failingSince"):
            _GOOGLE_STATUS["failingSince"] = now
        _GOOGLE_STATUS.update(lastError=now, errorCode=code or "unknown")


def _google_access_token() -> str:
    body = urlencode({
        "client_id": _required_env("GOOGLE_CLIENT_ID"),
        "client_secret": _required_env("GOOGLE_CLIENT_SECRET"),
        "refresh_token": _required_env("GOOGLE_REFRESH_TOKEN"),
        "grant_type": "refresh_token",
    }).encode("ascii")
    request = Request(
        "https://oauth2.googleapis.com/token",
        data=body,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    try:
        with urlopen(request, timeout=20) as response:
            token_doc = json.loads(response.read())
    except HTTPError as exc:
        reason = _google_error_code(exc)
        _google_note(False, reason)
        logger.warning("Google OAuth token request failed with status %s (%s)", exc.code, reason or "no error code")
        message = "Google Calendar authorization failed"
        if reason == "invalid_grant":
            message += " (invalid_grant: the Google refresh token expired or was revoked; reconnect Google)"
        elif reason:
            message += f" ({reason})"
        raise ApiError(502, message + ".") from exc
    except (URLError, TimeoutError) as exc:
        raise ApiError(502, "Could not reach Google Calendar.") from exc
    access_token = token_doc.get("access_token")
    if not isinstance(access_token, str) or not access_token:
        raise ApiError(502, "Google did not return an access token.")
    _google_note(True)
    return access_token


def _event_date(event: dict[str, Any]) -> str | None:
    start = event.get("start") or {}
    if isinstance(start.get("date"), str):
        return start["date"]
    start_time = start.get("dateTime")
    if not isinstance(start_time, str):
        return None
    try:
        return datetime.fromisoformat(start_time).date().isoformat()
    except ValueError:
        return None


def _calendar_session(event: dict[str, Any]) -> dict[str, Any] | None:
    day = _event_date(event)
    title = event.get("summary")
    if not day or not isinstance(title, str) or not title.strip() or event.get("status") == "cancelled":
        return None
    if not is_training_title(title, event.get("description")):
        return None  # meetings, interviews etc. are not plan sessions
    text = title.casefold()
    if any(word in text for word in ("hvile", "sprunget over", "skipped")) or "🛌" in title:
        kind = "Hvile"
    elif any(word in text for word in ("styrke", "strength", "gym")):
        kind = "Styrke"
    elif any(word in text for word in ("rolig", "easy", "restitution", "recovery")):
        kind = "Rolig"
    elif any(word in text for word in ("langtur", "long run", "longrun")):
        kind = "Langtur"
    elif any(word in text for word in ("interval", "interv", "rep")) or re.search(r"\b\d+\s*[x×]\s*\d+\b", text):
        kind = "Intervaller"
    elif any(word in text for word in ("tærskel", "threshold", "tempo")):
        kind = "Tærskel"
    elif re.search(r"\b(test|tidsprøve)\b", text):
        kind = "Test"
    elif re.search(r"(^|[^\w])(løb|race)\s*:", text) or re.search(r"\brace\b", text):
        kind = "Løb"
    else:
        kind = "Rolig"
    description = event.get("description") if isinstance(event.get("description"), str) else ""
    session: dict[str, Any] = {
        "date": day,
        "type": kind,
        "title": title.strip(),
        "hard": kind in {"Intervaller", "Tærskel", "Test", "Løb"},
        "event_id": event.get("id"),
        "description": description,
    }
    details = [line.strip() for line in description.splitlines() if line.strip()]
    if details:
        session["main"] = details
    return session


def _google_events() -> list[dict[str, Any]]:
    access_token = _google_access_token()
    calendar_id = quote(os.getenv("GOOGLE_CALENDAR_ID", "primary").strip() or "primary", safe="")
    now = datetime.now(UTC)
    query: dict[str, str] = {
        "timeMin": (now - timedelta(days=CALENDAR_RANGE_BACK_DAYS)).isoformat(),
        "timeMax": (now + timedelta(days=CALENDAR_RANGE_FORWARD_DAYS)).isoformat(),
        "singleEvents": "true",
        "orderBy": "startTime",
        "maxResults": "2500",
    }
    events: list[dict[str, Any]] = []
    while True:
        url = f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events?{urlencode(query)}"
        status, response = _json_request(url, headers={"Authorization": f"Bearer {access_token}"})
        if status != 200:
            raise ApiError(502, "Google Calendar could not return events.")
        rows = response.get("items", [])
        if not isinstance(rows, list):
            raise ApiError(502, "Google Calendar returned an invalid event list.")
        events.extend(item for item in rows if isinstance(item, dict))
        page = response.get("nextPageToken")
        if not page:
            break
        query["pageToken"] = page
    return events


def merge_with_snapshot(sessions: list[dict[str, Any]], snapshot: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Fill plan week, type and workout details from the snapshot plan (same date) and give
    every session a plan week number, so the app's week navigation always has start/end."""
    by_date: dict[str, dict[str, Any]] = {}
    for row in snapshot:
        if isinstance(row, dict) and isinstance(row.get("date"), str):
            by_date.setdefault(row["date"], row)
    anchor = None
    for row in sorted(by_date.values(), key=lambda r: r["date"]):
        if isinstance(row.get("week"), int):
            try:
                day = date.fromisoformat(row["date"])
            except ValueError:
                continue
            anchor = (day - timedelta(days=day.weekday())) - timedelta(weeks=row["week"] - 1)
            break
    merged = []
    for session in sessions:
        session = dict(session)
        if not is_training_title(session.get("title"), session.get("description")):
            continue  # never let a non-training event take over a plan session
        known = by_date.get(session["date"])
        if known and known.get("type") not in (None, "Ekstra"):
            for key, value in known.items():
                if key in {"date", "title", "status", "runs", "runIds", "otherActivities", "activities"}:
                    continue
                if key in {"type", "hard", "week"} or key not in session or session.get(key) in (None, "", []):
                    session[key] = value
        if not isinstance(session.get("week"), int):
            try:
                day = date.fromisoformat(session["date"])
            except ValueError:
                day = None
            if day is not None:
                monday = day - timedelta(days=day.weekday())
                if anchor is None:
                    anchor = monday
                number = (monday - anchor).days // 7 + 1
                if number >= 1:
                    session["week"] = number
        merged.append(session)
    return merged


def _calendar_plan() -> dict[str, Any]:
    now = time.monotonic()
    with _calendar_lock:
        cached = _calendar_cache["plan"]
        if isinstance(cached, dict) and now - float(_calendar_cache["at"]) < CALENDAR_CACHE_SECONDS:
            return cached
    events = _google_events()
    sessions = [session for session in (_calendar_session(item) for item in events) if session]
    sessions.sort(key=lambda item: (item["date"], item["title"]))
    try:
        bundle = export_static.decrypt_json(_site_data_doc(), _password())
    except (InvalidTag, KeyError, TypeError, ValueError) as exc:
        raise ApiError(503, "The dashboard snapshot could not be decrypted.") from exc
    dashboard_doc = bundle.get("dashboard") or {}
    activities = dashboard_doc.get("activities") or []
    sessions = merge_with_snapshot(sessions, (dashboard_doc.get("plan") or {}).get("sessions") or [])
    today = datetime.now(APP_TIMEZONE).date()
    plan = plan_view(sessions, activities, today)
    hrv = ((dashboard_doc.get("today") or {}).get("hrv") or {})
    plan["adaptiveProposal"] = adaptive_week_proposal(
        plan.get("sessions") or [], today, hrv.get("statusKey")
    )
    with _calendar_lock:
        _calendar_cache["at"] = time.monotonic()
        _calendar_cache["plan"] = plan
    return plan


# --- Manual body-composition log (InBody) ------------------------------------
# Stored encrypted in the GitHub data branch like analyses; mirrored into the snapshot hourly.
# Writes need a one-time token that is only delivered inside the encrypted GET response,
# i.e. only an unlocked app (holding the dashboard key) can write.

_body_lock = threading.Lock()
BODY_LIMITS = {"weightKg": (30.0, 250.0), "fatPct": (2.0, 60.0), "smmKg": (10.0, 90.0)}


def _body_entries_from_doc(doc: dict[str, Any] | None) -> list[dict[str, Any]]:
    if not doc:
        return []
    payload = export_static.decrypt_json(doc, _password())
    entries = payload.get("entries") if isinstance(payload, dict) else None
    return [row for row in entries or [] if isinstance(row, dict)]


def body_log_doc() -> dict[str, Any]:
    readonly = False
    try:
        branch = _ensure_data_branch()
        doc, _sha = _github_get_file(BODY_PATH, branch)
    except ApiError:
        try:
            doc = json.loads((SITE_DIR / "body.enc.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            raise ApiError(502, "Could not read the encrypted body log.")
        readonly = True
        logger.warning("Body log unavailable on GitHub; serving the snapshot mirror read-only")
    entries = _body_entries_from_doc(doc)
    payload: dict[str, Any] = {"version": 1, "entries": entries, "readonly": readonly}
    if not readonly:
        payload["writeToken"] = _issue_calendar_write_token()
    return _encrypt_for_site(payload, BODY_AAD)


def _validate_body_entry(entry: Any, today: date) -> dict[str, Any]:
    if not isinstance(entry, dict):
        raise ApiError(400, "entry must be an object.")
    try:
        day = date.fromisoformat(str(entry.get("date")))
    except ValueError as exc:
        raise ApiError(400, "date must use YYYY-MM-DD format.") from exc
    if day > today or day.year < 2000:
        raise ApiError(400, "date must not be in the future.")
    row: dict[str, Any] = {"id": secrets.token_hex(6), "date": day.isoformat()}
    for key, (low, high) in BODY_LIMITS.items():
        value = entry.get(key)
        if value in (None, ""):
            if key == "weightKg":
                raise ApiError(400, "weightKg is required.")
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= float(value) <= high:
            raise ApiError(400, f"{key} must be between {low:g} and {high:g}.")
        row[key] = round(float(value), 1)
    if "smmKg" in row and row["smmKg"] >= row["weightKg"]:
        raise ApiError(400, "smmKg must be lower than weightKg.")
    note = entry.get("note") or ""
    if not isinstance(note, str) or len(note) > 200:
        raise ApiError(400, "note must be text of at most 200 characters.")
    if note.strip():
        row["note"] = note.strip()
    return row


def update_body_log(payload: Any, token: str) -> dict[str, Any]:
    if not isinstance(payload, dict) or payload.get("action") not in {"add", "delete"}:
        raise ApiError(400, "action must be add or delete.")
    today = datetime.now(APP_TIMEZONE).date()
    row = _validate_body_entry(payload.get("entry"), today) if payload["action"] == "add" else None
    target = payload.get("id")
    if payload["action"] == "delete" and (not isinstance(target, str) or not 4 <= len(target) <= 32):
        raise ApiError(400, "id is required for delete.")
    if not _consume_calendar_write_token(token):
        raise ApiError(401, "Write confirmation expired. Refresh the app and try again.")
    with _body_lock:
        branch = _ensure_data_branch()
        doc, sha = _github_get_file(BODY_PATH, branch)
        entries = _body_entries_from_doc(doc)
        if row:
            if len(entries) >= 1000:
                raise ApiError(400, "The body log is full.")
            entries.append(row)
        else:
            before = len(entries)
            entries = [item for item in entries if item.get("id") != target]
            if len(entries) == before:
                raise ApiError(404, "No entry with that id.")
        entries.sort(key=lambda item: (item.get("date", ""), item.get("id", "")))
        new_doc = _encrypt_for_site({"version": 1, "entries": entries}, BODY_AAD)
        _github_put_file(new_doc, branch, sha, BODY_PATH, "Update encrypted body log")
    return {"ok": True, "count": len(entries), "id": row["id"] if row else target}


def _issue_calendar_write_token() -> str:
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _calendar_lock:
        for old, expiry in list(_calendar_write_tokens.items()):
            if expiry <= now:
                _calendar_write_tokens.pop(old, None)
        _calendar_write_tokens[token] = now + 900
    return token


def _consume_calendar_write_token(token: str) -> bool:
    now = time.time()
    with _calendar_lock:
        matched = next(
            (candidate for candidate in _calendar_write_tokens if hmac.compare_digest(candidate, token)),
            None,
        )
        if matched is None:
            return False
        expiry = _calendar_write_tokens.pop(matched)
        return expiry > now


def _validate_calendar_updates(
    updates: Any, events: list[dict[str, Any]], today: date,
) -> list[dict[str, Any]]:
    if not isinstance(updates, list) or not updates or len(updates) > 5:
        raise ApiError(400, "updates must contain one to five calendar changes.")
    current = {event.get("id"): event for event in events if isinstance(event.get("id"), str)}
    normalized: dict[str, str] = {}
    for update in updates:
        if not isinstance(update, dict):
            raise ApiError(400, "Each calendar change must be an object.")
        event_id, new_day = update.get("eventId"), update.get("date")
        if not isinstance(event_id, str) or event_id not in current or event_id in normalized:
            raise ApiError(400, "A calendar event id is invalid or repeated.")
        try:
            target = date.fromisoformat(new_day)
        except (TypeError, ValueError) as exc:
            raise ApiError(400, "Calendar dates must use YYYY-MM-DD format.") from exc
        monday = week_start(today)
        sunday = monday + timedelta(days=6)
        if target.weekday() == 5:
            raise ApiError(400, "Saturday must remain a rest day.")
        if target < today or target > sunday:
            raise ApiError(400, "Rescheduled runs must be on a future weekday or Sunday in this week.")
        event = current[event_id]
        if "date" not in (event.get("start") or {}):
            raise ApiError(400, "Only all-day calendar events can be rescheduled.")
        session = _calendar_session(event)
        if not session or session.get("type") not in RUN_PLAN_TYPES:
            raise ApiError(400, "Only planned running events can be rescheduled.")
        normalized[event_id] = target.isoformat()
    monday = week_start(today)
    sunday = monday + timedelta(days=6)
    week_runs = []
    for event in events:
        session = _calendar_session(event)
        if not session or session.get("type") not in RUN_PLAN_TYPES:
            continue
        day = normalized.get(event.get("id"), session["date"])
        if monday.isoformat() <= day <= sunday.isoformat():
            week_runs.append({"date": day, "hard": bool(session.get("hard"))})
    if len(week_runs) != 5 or len({row["date"] for row in week_runs}) != 5:
        raise ApiError(400, "The proposed week must keep exactly five separate run days.")
    if any(date.fromisoformat(row["date"]).weekday() == 5 for row in week_runs):
        raise ApiError(400, "Saturday must remain a rest day.")
    hard_days = sorted(date.fromisoformat(row["date"]) for row in week_runs if row["hard"])
    if len(hard_days) > 2 or any((b - a).days <= 1 for a, b in zip(hard_days, hard_days[1:])):
        raise ApiError(400, "Keep at most two hard sessions, never on consecutive days.")
    return [{"eventId": event_id, "date": day} for event_id, day in normalized.items()]


def _update_calendar_events(updates: list[dict[str, Any]]) -> int:
    access_token = _google_access_token()
    calendar_id = quote(os.getenv("GOOGLE_CALENDAR_ID", "primary").strip() or "primary", safe="")
    updated = 0
    for update in updates:
        end_day = (date.fromisoformat(update["date"]) + timedelta(days=1)).isoformat()
        url = (
            f"https://www.googleapis.com/calendar/v3/calendars/{calendar_id}/events/"
            f"{quote(update['eventId'], safe='')}"
        )
        status, _response = _json_request(
            url,
            method="PATCH",
            body={"start": {"date": update["date"]}, "end": {"date": end_day}},
            headers={"Authorization": f"******"},
        )
        if status not in (200, 201):
            with _calendar_lock:
                _calendar_cache.update({"at": 0.0, "plan": None})
            raise ApiError(502, f"Google Calendar updated {updated} events before an event failed.")
        updated += 1
    with _calendar_lock:
        _calendar_cache.update({"at": 0.0, "plan": None})
    return updated


def _response(handler: BaseHTTPRequestHandler, status: int, body: bytes,
              content_type: str = "application/json; charset=utf-8", cache: str = "no-store") -> None:
    handler.send_response(status)
    handler.send_header("Content-Type", content_type)
    handler.send_header("Content-Length", str(len(body)))
    handler.send_header("Cache-Control", cache)
    handler.send_header("X-Content-Type-Options", "nosniff")
    handler.send_header("X-Frame-Options", "DENY")
    handler.send_header("Referrer-Policy", "no-referrer")
    handler.send_header("Content-Security-Policy", export_static.CSP)
    handler.end_headers()
    handler.wfile.write(body)


class DashboardHandler(BaseHTTPRequestHandler):
    server_version = "GarminDashboard/1.0"

    def log_message(self, fmt: str, *args: Any) -> None:
        logger.info("%s - %s", self.address_string(), fmt % args)

    def _json(self, status: int, body: dict[str, Any]) -> None:
        _response(self, status, json.dumps(body).encode("utf-8"))

    def _dispatch_error(self, error: ApiError) -> None:
        self._json(error.status, {"error": error.message})

    def do_GET(self) -> None:
        path = self.path.split("?", 1)[0]
        try:
            if path == "/health":
                self._json(200, {"ok": True})
            elif path == "/api/health/google":
                # Probe Google now; returns only status codes, timestamps and non-secret fingerprints.
                try:
                    _google_access_token()
                except ApiError:
                    pass
                status = google_status()
                self._json(200 if status["errorCode"] is None else 503, status)
            elif path == "/api/calendar":
                plan = dict(_calendar_plan())
                plan["calendarWriteToken"] = _issue_calendar_write_token()
                self._json(200, _encrypt_for_site(plan, CALENDAR_AAD))
            elif path == "/api/analyses":
                self._json(200, _stored_analyses_doc())
            elif path == "/api/body":
                self._json(200, body_log_doc())
            else:
                self._serve_static(path)
        except ApiError as exc:
            self._dispatch_error(exc)
        except (BrokenPipeError, ConnectionResetError):
            return
        except Exception:
            logger.exception("Unhandled GET request failure for %s", path)
            self._json(500, {"error": "The server could not complete the request."})

    def do_POST(self) -> None:
        path = self.path.split("?", 1)[0]
        if path not in {"/api/analyses", "/api/calendar", "/api/body"}:
            self._json(404, {"error": "Not found."})
            return
        if path == "/api/body":
            token = self.headers.get("Authorization", "").removeprefix("Bearer ").strip()
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "Invalid Content-Length."})
                return
            if length <= 0 or length > 4096:
                self._json(413, {"error": "Request body must be between 1 byte and 4 KB."})
                return
            try:
                self._json(200, update_body_log(json.loads(self.rfile.read(length)), token))
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._json(400, {"error": "Request body must contain valid JSON."})
            except ApiError as exc:
                self._dispatch_error(exc)
            except Exception:
                logger.exception("Unhandled body log write failure")
                self._json(500, {"error": "The body log could not be updated."})
            return
        if path == "/api/calendar":
            supplied = self.headers.get("Authorization", "")
            token = supplied.removeprefix("Bearer ").strip()
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._json(400, {"error": "Invalid Content-Length."})
                return
            if length <= 0 or length > MAX_BODY_BYTES:
                self._json(413, {"error": "Request body must be between 1 byte and 64 KB."})
                return
            try:
                payload = json.loads(self.rfile.read(length))
                if not isinstance(payload, dict):
                    raise ApiError(400, "Request body must be a JSON object.")
                today = datetime.now(APP_TIMEZONE).date()
                updates = _validate_calendar_updates(payload.get("updates"), _google_events(), today)
                if not _consume_calendar_write_token(token):
                    raise ApiError(401, "The calendar write confirmation expired. Refresh the dashboard and try again.")
                count = _update_calendar_events(updates)
                self._json(200, {"ok": True, "updated": count})
            except (json.JSONDecodeError, UnicodeDecodeError):
                self._json(400, {"error": "Request body must contain valid JSON."})
            except ApiError as exc:
                self._dispatch_error(exc)
            except Exception:
                logger.exception("Unhandled calendar write failure")
                self._json(500, {"error": "The calendar could not be updated."})
            return
        expected = os.getenv("GARMIN_MCP_KEY", "")
        supplied = self.headers.get("Authorization", "")
        if not expected or not hmac.compare_digest(supplied, f"Bearer {expected}"):
            self._json(401, {"error": "Unauthorized."})
            return
        try:
            length = int(self.headers.get("Content-Length", "0"))
        except ValueError:
            self._json(400, {"error": "Invalid Content-Length."})
            return
        if length <= 0 or length > MAX_BODY_BYTES:
            self._json(413, {"error": "Request body must be between 1 byte and 64 KB."})
            return
        try:
            payload = json.loads(self.rfile.read(length))
            self._json(200, save_analysis(payload))
        except (json.JSONDecodeError, UnicodeDecodeError):
            self._json(400, {"error": "Request body must contain valid JSON."})
        except ApiError as exc:
            self._dispatch_error(exc)
        except Exception:
            logger.exception("Unhandled analysis write failure")
            self._json(500, {"error": "The analysis could not be saved."})

    def _serve_static(self, request_path: str) -> None:
        relative = request_path.lstrip("/") or "index.html"
        if relative.rstrip("/") == "privacy":  # Public privacy policy (Google OAuth consent screen).
            relative = "privacy.html"
        target = (SITE_DIR / relative).resolve()
        if target != SITE_DIR and SITE_DIR not in target.parents:
            self._json(404, {"error": "Not found."})
            return
        if target.is_dir():
            target = target / "index.html"
        try:
            body = target.read_bytes()
        except OSError:
            self._json(404, {"error": "Dashboard files have not been published yet."})
            return
        content_type = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
        if target.name.endswith(".webmanifest"):
            content_type = "application/manifest+json"
        if target.name in {"index.html", "privacy.html", "sw.js", "app.js", "manifest.webmanifest"}:
            cache = "no-cache"
        elif target.parent.name in {"static", "icons"} and request_path.split("?")[0] != "/":
            cache = "public, max-age=86400"
        else:
            cache = "public, max-age=0, must-revalidate"
        _response(self, 200, body, content_type, cache)


def main() -> None:
    logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO").upper())
    port = int(os.getenv("PORT", "10000"))
    server = ThreadingHTTPServer(("0.0.0.0", port), DashboardHandler)
    logger.info("Dashboard API listening on port %s", port)
    server.serve_forever()


if __name__ == "__main__":
    main()
