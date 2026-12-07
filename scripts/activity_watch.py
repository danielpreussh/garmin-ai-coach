#!/usr/bin/env python3
"""No-AI Garmin activity poller.

Every POLL_SECONDS (default 180) between 05:00 and 23:59 Europe/Copenhagen it lists the owner's
Garmin activities from the last 2 days using the saved token store (no SSO login in the loop)
and POSTs each new activity id to the routine webhook ("Ny aktivitet fra Garmin").

Env: GARMINTOKENS, ROUTINE_WEBHOOK_URL, ROUTINE_WEBHOOK_KEY (loaded from
$ROUTINE_WEBHOOK_ENV_FILE if not set). Secrets are never logged.

  activity_watch.py            run forever
  activity_watch.py --once     one poll, then exit
  activity_watch.py --test     POST {"source":"garmin-poller","test":true} and report status
"""
from __future__ import annotations

import json
import logging
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Europe/Copenhagen")
STATE_DIR = Path(os.getenv("COACH_STATE_DIR", "./coach-state"))
SEEN_FILE = STATE_DIR / "watch_seen.json"
ANALYSED_FILE = STATE_DIR / "analysed.json"
LOG_FILE = STATE_DIR / "watch.log"
SECRETS_FILE = Path(os.getenv("ROUTINE_WEBHOOK_ENV_FILE", ".env.webhook"))
POLL_SECONDS = int(os.getenv("WATCH_POLL_SECONDS", "180"))
MAX_BACKOFF = 30 * 60
ACTIVE_FROM_HOUR = 5  # active 05:00-23:59 local

log = logging.getLogger("activity_watch")


def setup_logging() -> None:
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    fmt = logging.Formatter("%(asctime)s %(levelname)s %(message)s", "%Y-%m-%d %H:%M:%S%z")
    fh = logging.FileHandler(LOG_FILE)
    fh.setFormatter(fmt)
    log.addHandler(fh)
    if sys.stdout.isatty() or "--test" in sys.argv or "--once" in sys.argv:
        sh = logging.StreamHandler(sys.stdout)
        sh.setFormatter(fmt)
        log.addHandler(sh)
    log.setLevel(logging.INFO)
    # Keep the log from growing forever.
    try:
        if LOG_FILE.stat().st_size > 2_000_000:
            lines = LOG_FILE.read_text().splitlines()[-5000:]
            LOG_FILE.write_text("\n".join(lines) + "\n")
    except OSError:
        pass


def load_secrets() -> None:
    if os.getenv("ROUTINE_WEBHOOK_URL") and os.getenv("ROUTINE_WEBHOOK_KEY"):
        return
    for line in SECRETS_FILE.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        v = v.strip().strip("'").strip('"')
        os.environ.setdefault(k.strip(), v)


def redact(text: str) -> str:
    for name in ("ROUTINE_WEBHOOK_URL", "ROUTINE_WEBHOOK_KEY"):
        val = os.getenv(name)
        if val:
            text = text.replace(val, f"<{name}>")
    return text


# ---------------- state ----------------

def read_json(path: Path, default):
    try:
        return json.loads(path.read_text())
    except (OSError, ValueError):
        return default


def analysed_ids() -> set[str]:
    data = read_json(ANALYSED_FILE, {})
    items = data.get("analysed", []) if isinstance(data, dict) else data
    out = set()
    for it in items or []:
        if isinstance(it, dict) and it.get("id") is not None:
            out.add(str(it["id"]))
        elif isinstance(it, (str, int)):
            out.add(str(it))
    return out


def load_seen() -> dict | None:
    data = read_json(SEEN_FILE, None)
    if isinstance(data, dict) and isinstance(data.get("seen"), list):
        return data
    return None


def save_seen(state: dict) -> None:
    state["seen"] = sorted(set(state["seen"]))[-500:]
    state["updated"] = datetime.now(TZ).isoformat(timespec="seconds")
    tmp = SEEN_FILE.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2))
    tmp.replace(SEEN_FILE)


# ---------------- garmin ----------------

class RateLimited(Exception):
    pass


_client = None


def garmin_client():
    """Load the saved token store once and reuse the client. Never does an SSO password login."""
    global _client
    if _client is None:
        from garminconnect import Garmin
        tokenstore = os.path.expanduser(os.getenv("GARMINTOKENS", "~/.garminconnect"))
        c = Garmin()  # no credentials -> can only resume from tokens
        c.login(tokenstore=tokenstore)
        _client = c
    return _client


def list_recent_activities() -> list[dict]:
    global _client
    today = datetime.now(TZ).date()
    start = (today - timedelta(days=1)).isoformat()
    try:
        acts = garmin_client().get_activities_by_date(start, today.isoformat())
    except Exception as exc:  # reset client so next attempt reloads tokens from disk
        msg = str(exc)
        _client = None
        if "429" in msg or "Too Many" in msg or type(exc).__name__ == "GarminConnectTooManyRequestsError":
            raise RateLimited(msg[:200]) from exc
        raise
    return acts or []


# ---------------- webhook ----------------

AUTH_MODE_FILE = STATE_DIR / "watch_auth_mode.txt"
AUTH_MODES = ("bearer", "x-webhook-key", "query")


def _build_request(payload: dict, mode: str) -> urllib.request.Request:
    url = os.environ["ROUTINE_WEBHOOK_URL"]
    key = os.environ["ROUTINE_WEBHOOK_KEY"]
    headers = {"Content-Type": "application/json", "User-Agent": "garmin-poller/1.0"}
    if mode == "bearer":
        headers["Authorization"] = f"Bearer {key}"
    elif mode == "x-webhook-key":
        headers["X-Webhook-Key"] = key
    else:
        sep = "&" if urllib.parse.urlsplit(url).query else "?"
        url = f"{url}{sep}key={urllib.parse.quote(key)}"
    return urllib.request.Request(url, data=json.dumps(payload).encode(), headers=headers, method="POST")


def post_webhook(payload: dict) -> tuple[int, str]:
    """POST with the known-good auth mode; on 401/403 try the others once. Returns (status, mode)."""
    known = AUTH_MODE_FILE.read_text().strip() if AUTH_MODE_FILE.exists() else ""
    order = [known] + [m for m in AUTH_MODES if m != known] if known in AUTH_MODES else list(AUTH_MODES)
    status, mode = 0, order[0]
    for mode in order:
        try:
            with urllib.request.urlopen(_build_request(payload, mode), timeout=30) as resp:
                status = resp.status
                body = resp.read(300).decode("utf-8", "replace")
        except urllib.error.HTTPError as err:
            status = err.code
            body = err.read(300).decode("utf-8", "replace") if err.fp else ""
        except Exception as exc:
            log.warning("webhook POST failed (%s): %s", mode, redact(str(exc))[:200])
            return 0, mode
        log.info("webhook POST auth=%s -> HTTP %s %s", mode, status, redact(body).replace("\n", " ")[:200])
        if 200 <= status < 300:
            if known != mode:
                AUTH_MODE_FILE.write_text(mode + "\n")
            return status, mode
        if status not in (401, 403):
            return status, mode
    return status, mode


# ---------------- main loop ----------------

def poll_once(state: dict | None) -> dict:
    acts = list_recent_activities()
    current = []
    for a in acts:
        aid = a.get("activityId")
        if aid is None:
            continue
        current.append((str(aid), a))
    if state is None:
        state = {"seen": [aid for aid, _ in current] + sorted(analysed_ids()),
                 "seeded": datetime.now(TZ).isoformat(timespec="seconds")}
        save_seen(state)
        log.info("first run: seeded seen-state with %d ids (no webhooks fired)", len(state["seen"]))
        return state
    seen = set(state["seen"]) | analysed_ids()
    new = [(aid, a) for aid, a in current if aid not in seen]
    new.sort(key=lambda x: x[1].get("startTimeLocal") or "")
    for aid, a in new:
        type_key = (a.get("activityType") or {}).get("typeKey")
        payload = {"source": "garmin-poller", "activityId": int(aid) if aid.isdigit() else aid,
                   "activityType": type_key, "startTimeLocal": a.get("startTimeLocal")}
        log.info("new activity %s type=%s start=%s -> webhook", aid, type_key, a.get("startTimeLocal"))
        status, _ = post_webhook(payload)
        if 200 <= status < 300:
            state["seen"].append(aid)
            save_seen(state)
        else:
            log.warning("activity %s not marked seen (HTTP %s); will retry next poll", aid, status)
    log.info("poll ok: %d activities in window, %d new", len(current), len(new))
    return state


def in_active_window(now: datetime) -> bool:
    return now.hour >= ACTIVE_FROM_HOUR


def seconds_until_active(now: datetime) -> float:
    target = now.replace(hour=ACTIVE_FROM_HOUR, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def main() -> int:
    setup_logging()
    load_secrets()
    if "--test" in sys.argv:
        status, mode = post_webhook({"source": "garmin-poller", "test": True})
        print(f"test webhook: HTTP {status} (auth={mode})")
        return 0 if 200 <= status < 300 else 1
    state = load_seen()
    if "--once" in sys.argv:
        poll_once(state)
        return 0
    log.info("watcher started pid=%d interval=%ss window=%02d:00-23:59 %s", os.getpid(), POLL_SECONDS, ACTIVE_FROM_HOUR, TZ.key)
    failures = 0
    while True:
        now = datetime.now(TZ)
        if not in_active_window(now):
            wait = min(seconds_until_active(now), 3600)
            time.sleep(wait)
            continue
        try:
            state = poll_once(state)
            failures = 0
            wait = POLL_SECONDS
        except RateLimited as exc:
            failures += 1
            wait = min(POLL_SECONDS * 2 ** failures, MAX_BACKOFF)
            log.warning("Garmin rate-limited (429): %s; backing off %ds", exc, wait)
        except Exception as exc:
            failures += 1
            wait = min(POLL_SECONDS * 2 ** (failures - 1), MAX_BACKOFF)
            log.warning("poll error %s: %s; retry in %ds", type(exc).__name__, redact(str(exc))[:200], wait)
        time.sleep(wait)


if __name__ == "__main__":
    try:
        sys.exit(main())
    except KeyboardInterrupt:
        sys.exit(0)
