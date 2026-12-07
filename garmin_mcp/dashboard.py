"""Localhost, read-only training dashboard built on Garmin Connect data."""

from __future__ import annotations

import json
import os
import threading
import time
import webbrowser
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from garminconnect import Garmin

from garmin_mcp import shoes as shoes_mod, compact, race_tools, vo2max
from garmin_mcp.dashboard_data import (
    similar_session_comparisons,
    build_dashboard,
    export_history_rows,
    merge_hrv_history,
    plan_view,
    fueling_hint,
    DEFAULT_GOALS,
    sleep_performance_analysis,
    LEG_ACTIVITY_TYPES,
    leg_activity_row,
    match_race_legs,
    monthly_bests,
    normalize_activity,
    normalize_race,
    races_view,
    record_activity_row,
    records_view,
    weight_history,
)

PAGE = Path(__file__).with_name("dashboard.html")
EXPORT_DIR = Path(__file__).resolve().parents[1] / "export" / "epix-pro-gen2"
HOST = "127.0.0.1"
TTL_SECONDS = 120
PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_PLAN_PATHS = (PROJECT_DIR / "plan.json")
DEFAULT_GOALS_PATH = PROJECT_DIR / "goals.json"
DEFAULT_RACES_PATH = PROJECT_DIR / "races.json"
LEG_TYPES = set().union(*LEG_ACTIVITY_TYPES.values())
ACTIVITY_CACHE_LIMIT = 64
RECORDS_TTL_SECONDS = 1800
RECORDS_SINCE = "2000-01-01"
MAX_DETAIL_CALLS = 40
CHILD_TYPES = {"open_water_swimming", "lap_swimming", "running", "cycling", "road_biking"}

_lock = threading.Lock()
_cache: dict[str, object] = {"at": 0.0, "payload": None}
_activity_cache: dict[int, dict] = {}
_detail_cache: dict[int, dict] = {}
_records_cache: dict[str, object] = {"at": 0.0, "payload": None}
_client_holder: dict[str, Garmin] = {}


def garmin_client() -> Garmin:
    """Log in with the same local token store as the MCP server, once per process."""
    with _lock:
        client = _client_holder.get("client")
    if client is not None:
        return client
    client = Garmin()
    client.login(tokenstore=os.getenv("GARMINTOKENS", "~/.garminconnect"))
    with _lock:
        _client_holder["client"] = client
    return client


def plan_path() -> Path | None:
    """PLAN_PATH if set, else plan.json in the project folder, else the coach folder."""
    configured = os.getenv("PLAN_PATH")
    if configured:
        return Path(configured).expanduser()
    for candidate in DEFAULT_PLAN_PATHS:
        if candidate.exists():
            return candidate
    return None


def load_plan() -> list | None:
    """Read the training plan as a list of sessions; None when missing or unreadable."""
    path = plan_path()
    if path is None or not path.exists():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(data, dict):
        data = data.get("sessions")
    return data if isinstance(data, list) else None


def load_goals() -> list:
    """Goals from GOALS_PATH or goals.json in the project folder, else the built-in defaults."""
    path = Path(os.getenv("GOALS_PATH") or DEFAULT_GOALS_PATH).expanduser()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return DEFAULT_GOALS
    if isinstance(data, dict):
        data = data.get("goals")
    return data if isinstance(data, list) and data else DEFAULT_GOALS


def load_races() -> list:
    """Race results from RACES_PATH or races.json in the project folder; [] if missing or invalid."""
    path = Path(os.getenv("RACES_PATH") or DEFAULT_RACES_PATH).expanduser()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return []
    if isinstance(data, dict):
        data = data.get("races")
    return data if isinstance(data, list) else []


def _attach_plan_comparisons(activities: list, sessions: list) -> None:
    """Garmin names runs by place ("Aalborg Løb"), so also compare repeat sessions by the
    planned session title (e.g. "6×800 m") the run was matched to."""
    titles = {}
    for session in sessions:
        for run_id in session.get("runIds") or []:
            titles[run_id] = session.get("title") or ""
    if not titles:
        return
    proxies = [dict(activity, name=titles[activity.get("id")]) for activity in activities
               if activity.get("id") in titles and not activity.get("similarSession")]
    for activity_id, comparison in similar_session_comparisons(proxies).items():
        for activity in activities:
            if activity.get("id") == activity_id and not activity.get("similarSession"):
                activity["similarSession"] = comparison


def with_plan(payload: dict, gear: dict | None = None) -> dict:
    """Attach this and next week's plan, matched against the activity feed, plus the shoe for each session."""
    try:
        today = date.fromisoformat(payload.get("date"))
    except (TypeError, ValueError):
        today = date.today()
    plan = load_plan()
    view = plan_view(plan, payload.get("activities") or [], today)
    path = plan_path()
    view["path"] = str(path) if path else None
    _attach_plan_comparisons(payload.get("activities") or [], view.get("sessions") or [])
    shoes = shoes_mod.load_shoes()
    payload["plan"] = shoes_mod.attach(view, shoes)
    payload["shoes"] = shoes_mod.view(shoes, view.get("sessions") or [], today, gear) if shoes else None
    return payload


def attach_interval_reps(payload: dict, today: date, limit: int = 6) -> None:
    """Attach work reps from Garmin laps to recent interval runs so the forecast can use them."""
    rows = ((payload.get("runYear") or {}).get("list")) or []
    first = (today - timedelta(days=race_tools.INTERVAL_DAYS)).isoformat()
    picked = [row for row in rows if isinstance(row, dict) and row.get("id")
              and first <= str(row.get("date")) <= today.isoformat() and race_tools.is_interval_run(row)]
    picked.sort(key=lambda row: str(row.get("date")), reverse=True)
    for row in picked[:limit]:
        reps = race_tools.work_reps(activity_extra(int(row["id"])).get("laps"))
        if reps:
            row["reps"] = reps


def activity_extra(activity_id: int) -> dict:
    """Per-km splits, laps and HR-zone bounds for one activity, cached in memory."""
    with _lock:
        cached = _activity_cache.get(activity_id)
    if cached is not None:
        return cached
    client = garmin_client()
    details = client.get_activity_details(activity_id, maxchart=10000, maxpoly=0)
    economy = compact.hr_band_running_economy(details)
    technique = compact.running_technique_metrics(details)
    laps_warning = None
    try:
        lap_details = compact.compact_activity_details(
            {"activityId": activity_id}, client.get_activity_splits(activity_id)
        )
        laps = lap_details["laps"] if lap_details else []
    except Exception as exc:
        laps = []
        laps_warning = type(exc).__name__
    try:
        zones = compact.compact_hr_zones(client.get_activity_hr_in_timezones(activity_id))
    except Exception:  # Zone bounds are optional.
        zones = None
    result = {
        "id": activity_id,
        "kmSplits": compact.km_splits(details),
        "economy": economy,
        "technique": technique,
        "hrZones": zones,
        "laps": laps,
        "lapsWarning": laps_warning,
    }
    with _lock:
        if len(_activity_cache) >= ACTIVITY_CACHE_LIMIT:
            _activity_cache.pop(next(iter(_activity_cache)))
        _activity_cache[activity_id] = result
    return result


def with_saved_hrv(payload: dict) -> dict:
    """Use the local Epix extract so the HRV chart is the full saved history."""
    path = EXPORT_DIR / "hrv_daily.json"
    if not path.exists():
        return payload
    try:
        rows = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return payload
    today = payload.get("today")
    hrv = today.get("hrv") if isinstance(today, dict) else None
    if not isinstance(hrv, dict):
        return payload
    hrv["history"] = merge_hrv_history(hrv.get("history"), export_history_rows(rows))
    return payload


def dashboard_payload(refresh: bool = False) -> dict:
    """Reuse a recent payload so the page can be reopened without another sync."""
    now = time.time()
    with _lock:
        cached = _cache["payload"]
        fresh = isinstance(cached, dict) and now - float(_cache["at"]) < TTL_SECONDS
        if fresh and not refresh:
            return cached  # type: ignore[return-value]
    client = garmin_client()
    dashboard = build_dashboard(client, overrides=compact.load_record_overrides(), goals_config=load_goals())
    payload = with_plan(with_saved_hrv(dashboard), shoes_mod.fetch_gear(client))
    sleep_by_date: dict[str, dict] = {}
    hrv = (payload.get("today") or {}).get("hrv") or {}
    hrv_by_date = {
        row["date"]: {"lastNight": row.get("lastNight"), "status": row.get("status")}
        for row in hrv.get("history") or []
        if isinstance(row, dict) and isinstance(row.get("date"), str)
    }
    hard_runs = [
        activity for activity in payload.get("activities") or []
        if activity.get("sport") == "run"
        and ((activity.get("aerobic") or 0) >= 3.5 or (activity.get("anaerobic") or 0) >= 2)
    ][:20]
    for activity in hard_runs:
        previous_day = (date.fromisoformat(activity["date"]) - timedelta(days=1)).isoformat()
        if previous_day in sleep_by_date:
            continue
        try:
            sleep_by_date[previous_day] = compact.compact_sleep(client.get_sleep_data(previous_day)) or {}
        except Exception as exc:
            payload.setdefault("warnings", []).append(f"Søvn {previous_day}: {type(exc).__name__}")
    payload["sleepPerformance"] = sleep_performance_analysis(
        payload.get("activities") or [],
        (payload.get("plan") or {}).get("sessions") or [],
        sleep_by_date,
        hrv_by_date,
    )
    economy_series = []
    technique_series = []
    for activity in (payload.get("activities") or [])[:30]:
        if activity.get("sport") != "run":
            continue
        try:
            extra = activity_extra(int(activity["id"]))
        except Exception as exc:
            payload.setdefault("warnings", []).append(f"Løbedata {activity.get('date')}: {type(exc).__name__}")
            continue
        technique = extra.get("technique")
        if technique and any(value is not None for value in technique.values()):
            technique_series.append({"date": activity["date"], **technique})
        economy = extra.get("economy") if (activity.get("averageHr") or 0) <= 155 else None
        if economy:
            economy_series.append({
                "date": activity["date"],
                "pace": economy["paceSecondsPerKm"],
                "averageHr": economy["averageHr"],
                "distanceM": economy["distanceM"],
            })
    payload["runningEconomy"] = {"hrMin": 130, "hrMax": 140, "series": sorted(economy_series, key=lambda row: row["date"])}
    payload["runningTechnique"] = sorted(technique_series, key=lambda row: row["date"])
    today = date.fromisoformat(payload.get("date") or date.today().isoformat())
    try:
        payload["weight"] = weight_history(
            client.get_weigh_ins((today - timedelta(days=365)).isoformat(), today.isoformat())
        )
    except Exception as exc:
        payload["weight"] = []
        payload.setdefault("warnings", []).append(f"Vægt: {type(exc).__name__}")
    sessions = (payload.get("plan") or {}).get("sessions") or []
    today_session = next(
        (session for session in sessions if session.get("date") == payload.get("date")),
        None,
    )
    latest_weight = (payload.get("weight") or [{}])[-1].get("value") if payload.get("weight") else None
    try:
        attach_interval_reps(payload, date.fromisoformat(str(payload.get("date"))))
    except Exception:  # Optional input for the forecast.
        pass
    try:
        payload.update(race_tools.summary(payload, load_races()))
    except Exception as exc:  # Optional cards; never break the dashboard.
        payload.setdefault("warnings", []).append(f"Prognose: {type(exc).__name__}")
    payload["fueling"] = fueling_hint(today_session, latest_weight)
    try:
        payload["fitnessAge"] = vo2max.fitness_age(client.get_fitnessage_data(payload.get("date") or date.today().isoformat()))
    except Exception:  # Optional card.
        payload["fitnessAge"] = None
    with _lock:
        _cache["at"] = time.time()
        _cache["payload"] = payload
    return payload


def _activity_detail(client: Garmin, activity_id: int, budget: list[int]) -> dict | None:
    """get_activity with an in-memory cache and a per-refresh call budget."""
    with _lock:
        cached = _detail_cache.get(activity_id)
    if cached is not None:
        return cached
    if budget[0] <= 0:
        return None
    budget[0] -= 1
    try:
        detail = client.get_activity(activity_id)
    except Exception:  # A missing detail only removes one fallback row.
        return None
    if isinstance(detail, dict):
        with _lock:
            _detail_cache[activity_id] = detail
        return detail
    return None


def records_payload(refresh: bool = False) -> dict:
    """All-time records: Garmin PRs plus fallbacks from every activity, cached for 30 minutes."""
    now = time.time()
    with _lock:
        cached = _records_cache["payload"]
        if isinstance(cached, dict) and not refresh and now - float(_records_cache["at"]) < RECORDS_TTL_SECONDS:
            return cached  # type: ignore[return-value]
    client = garmin_client()
    warnings: list[str] = []
    overrides = compact.load_record_overrides()
    excluded = compact.excluded_activity_ids(overrides)
    try:
        prs = compact.apply_record_overrides(compact.compact_personal_records(client.get_personal_record()), overrides)
    except Exception as exc:
        prs = []
        warnings.append(f"Rekorder: {type(exc).__name__}")
    try:
        raw = client.get_activities_by_date(RECORDS_SINCE, date.today().isoformat())
    except Exception as exc:
        raw = []
        warnings.append(f"Aktiviteter: {type(exc).__name__}")
    rows = [row for row in (record_activity_row(item) for item in raw or []) if row]
    known = {row["id"] for row in rows}
    budget = [MAX_DETAIL_CALLS]
    for item in raw or []:
        if not isinstance(item, dict) or (item.get("activityType") or {}).get("typeKey") != "multi_sport":
            continue
        detail = _activity_detail(client, item["activityId"], budget)
        meta = (detail or {}).get("metadataDTO") or {}
        for child_id, child_type in zip(meta.get("childIds") or [], meta.get("childActivityTypes") or []):
            if child_type not in CHILD_TYPES or child_id in known:
                continue
            child = _activity_detail(client, child_id, budget)
            row = record_activity_row(child)
            if row:
                row["name"] = " · ".join(part for part in (item.get("activityName"), row["name"]) if part)
                rows.append(row)
                known.add(child_id)
    for pr in prs:
        activity_id = pr.get("activityId")
        if activity_id and activity_id not in known:
            row = record_activity_row(_activity_detail(client, activity_id, budget))
            if row:
                rows.append(row)
                known.add(activity_id)
    payload = records_view(prs, rows, excluded)
    payload["monthly"] = {key: monthly_bests(rows, key, excluded) for key in ("1k", "1mi", "5k", "10k")}
    payload["warnings"] = warnings
    payload["fetchedAt"] = time.strftime("%Y-%m-%d %H:%M")
    with _lock:
        _records_cache["at"] = time.time()
        _records_cache["payload"] = payload
    return payload


STATIC_DIR = Path(__file__).resolve().parent / "static"
# Only these files are served from /static/; anything else (including ../ paths) is a 404.
STATIC_FILES = {
    "gefion.webp": "image/webp",
    "finish.webp": "image/webp",
    "run.webp": "image/webp",
    "bike1.webp": "image/webp",
    "bike2.webp": "image/webp",
    "outfit-variable.woff2": "font/woff2",
    "barlow-condensed-500.woff2": "font/woff2",
    "barlow-condensed-600.woff2": "font/woff2",
    "barlow-condensed-700.woff2": "font/woff2",
}


def static_file(url_path: str) -> tuple[bytes, str] | None:
    """Bytes and content type for a whitelisted /static/<name> path, else None."""
    if not url_path.startswith("/static/"):
        return None
    name = url_path[len("/static/"):]
    content_type = STATIC_FILES.get(name)
    if content_type is None:
        return None
    try:
        return (STATIC_DIR / name).read_bytes(), content_type
    except OSError:
        return None


_races_cache: dict[str, object] = {"at": 0.0, "payload": None}


def race_day_legs(client: Garmin, day: str, explicit: dict, budget: list[int],
                  allowed: list[str] | None = None, auto: bool = True) -> dict:
    """Garmin activities for one race day (incl. multisport children), one per allowed leg.
    auto=False links only the pinned activity_ids (for races with a placeholder date)."""
    explicit = {leg: value for leg, value in (explicit or {}).items() if allowed is None or leg in allowed}
    if not auto and not explicit:
        return {}
    raw = (client.get_activities_by_date(day, day) or []) if auto else []
    rows = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = (item.get("activityType") or {}).get("typeKey")
        if kind in LEG_TYPES:
            rows.append(leg_activity_row(item))
        elif kind == "multi_sport":
            meta = (_activity_detail(client, item["activityId"], budget) or {}).get("metadataDTO") or {}
            for child_id, child_type in zip(meta.get("childIds") or [], meta.get("childActivityTypes") or []):
                if child_type in LEG_TYPES:
                    rows.append(leg_activity_row(_activity_detail(client, child_id, budget), item.get("activityName")))
    known = {row["id"] for row in rows if row}
    for activity_id in explicit.values():
        if activity_id not in known:
            rows.append(leg_activity_row(_activity_detail(client, activity_id, budget)))
    matched = match_race_legs([row for row in rows if row], explicit)
    if allowed is not None and isinstance(matched, dict):
        matched = {leg: value for leg, value in matched.items() if leg in allowed}
    return matched


def races_payload(refresh: bool = False) -> dict:
    """races.json with splits maths plus the matching Garmin legs, cached for 30 minutes."""
    now = time.time()
    with _lock:
        cached = _races_cache["payload"]
        if isinstance(cached, dict) and not refresh and now - float(_races_cache["at"]) < RECORDS_TTL_SECONDS:
            return cached  # type: ignore[return-value]
    raw = load_races()
    warnings: list[str] = []
    legs: dict[str, dict] = {}
    races = [race for race in (normalize_race(item) for item in raw) if race]
    if races:
        try:
            client = garmin_client()
        except Exception as exc:
            client = None
            warnings.append(f"Garmin: {type(exc).__name__}")
        budget = [MAX_DETAIL_CALLS]
        for race in races:
            if client is None:
                break
            try:
                legs[race["id"]] = race_day_legs(client, race["date"], race["activityIds"], budget,
                                                 race.get("legs"), race.get("autoLink", True))
            except Exception as exc:  # Results still show without Garmin data.
                warnings.append(f"Aktiviteter {race['date']}: {type(exc).__name__}")
    payload = races_view(raw, legs)
    payload["warnings"] = warnings
    payload["fetchedAt"] = datetime.now().isoformat(timespec="seconds")
    with _lock:
        _races_cache["at"] = time.time()
        _races_cache["payload"] = payload
    return payload


_vo2_cache: dict[str, object] = {"at": 0.0, "payload": None}


def vo2max_payload(refresh: bool = False) -> dict:
    """VO2max history (running + cycling), trends, fitness age and the training analysis; cached 30 minutes."""
    now = time.time()
    with _lock:
        cached = _vo2_cache["payload"]
        if isinstance(cached, dict) and not refresh and now - float(_vo2_cache["at"]) < RECORDS_TTL_SECONDS:
            return cached  # type: ignore[return-value]
    client = garmin_client()
    today = date.today()
    warnings: list[str] = []
    series = vo2max.fetch_history(client, today)  # disk cache; the last 45 days are always re-read
    activities: list[dict] = []
    first = (series.get("run") or series.get("cycling") or [{"date": today.isoformat()}])[0]["date"]
    try:
        start = date.fromisoformat(first) - timedelta(days=35)
        raw = client.get_activities_by_date(start.isoformat(), today.isoformat()) or []
        activities = [row for row in (normalize_activity(item, 50) for item in raw if isinstance(item, dict)) if row]
    except Exception as exc:
        warnings.append(f"Aktiviteter: {type(exc).__name__}")
    try:
        fitness = client.get_fitnessage_data(today.isoformat())
    except Exception as exc:
        fitness = None
        warnings.append(f"Fitnessalder: {type(exc).__name__}")
    try:
        races = [race for race in (normalize_race(item) for item in load_races()) if race]
    except Exception:
        races = []
    goal_seconds = int(os.getenv("GOAL_5K_SECONDS", "1200"))
    payload = vo2max.build_payload(series, activities, today, fitness, load_plan(), races, goal_seconds)
    payload["warnings"] = warnings
    payload["fetchedAt"] = datetime.now().isoformat(timespec="seconds")
    with _lock:
        _vo2_cache["at"] = time.time()
        _vo2_cache["payload"] = payload
    return payload


class Handler(BaseHTTPRequestHandler):
    """Serve the page and one JSON endpoint. Nothing is written back to Garmin."""

    def log_message(self, fmt: str, *args: object) -> None:
        print(f"[dashboard] {self.address_string()} {fmt % args}", flush=True)

    def _send(self, code: int, body: bytes, content_type: str, cache: str = "no-store") -> None:
        self.send_response(code)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", cache)
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:  # noqa: N802
        path = urlparse(self.path)
        if path.path in {"/", "/index.html"}:
            self._send(200, PAGE.read_bytes(), "text/html; charset=utf-8")
            return
        if path.path.startswith("/static/"):
            found = static_file(path.path)
            if found is None:
                self._send(404, "Ikke fundet".encode(), "text/plain; charset=utf-8")
            else:
                self._send(200, found[0], found[1], cache="public, max-age=86400")
            return
        if path.path == "/favicon.ico":
            self.send_response(204)
            self.end_headers()
            return
        if path.path == "/api/records":
            refresh = parse_qs(path.query).get("refresh", ["0"])[0] == "1"
            try:
                payload = records_payload(refresh=refresh)
            except Exception as exc:
                self._send(500, json.dumps({"error": type(exc).__name__}).encode(), "application/json")
                return
            self._send(200, json.dumps(payload).encode(), "application/json; charset=utf-8")
            return
        if path.path == "/api/races":
            refresh = parse_qs(path.query).get("refresh", ["0"])[0] == "1"
            try:
                payload = races_payload(refresh=refresh)
            except Exception as exc:
                self._send(500, json.dumps({"error": type(exc).__name__}).encode(), "application/json")
                return
            self._send(200, json.dumps(payload).encode(), "application/json; charset=utf-8")
            return
        if path.path == "/api/vo2max":
            refresh = parse_qs(path.query).get("refresh", ["0"])[0] == "1"
            try:
                payload = vo2max_payload(refresh=refresh)
            except Exception as exc:
                self._send(500, json.dumps({"error": type(exc).__name__}).encode(), "application/json")
                return
            self._send(200, json.dumps(payload).encode(), "application/json; charset=utf-8")
            return
        if path.path == "/api/activity":
            raw_id = parse_qs(path.query).get("id", [""])[0]
            if not raw_id.isdigit() or len(raw_id) > 20:
                self._send(400, json.dumps({"error": "id"}).encode(), "application/json")
                return
            try:
                payload = activity_extra(int(raw_id))
            except Exception as exc:
                self._send(500, json.dumps({"error": type(exc).__name__}).encode(), "application/json")
                return
            self._send(200, json.dumps(payload).encode(), "application/json; charset=utf-8")
            return
        if path.path != "/api/dashboard":
            self._send(404, "Ikke fundet".encode(), "text/plain; charset=utf-8")
            return
        refresh = parse_qs(path.query).get("refresh", ["0"])[0] == "1"
        try:
            payload = dashboard_payload(refresh=refresh)
        except Exception as exc:
            message = json.dumps({"error": type(exc).__name__}).encode()
            self._send(500, message, "application/json")
            return
        self._send(200, json.dumps(payload).encode(), "application/json; charset=utf-8")


def serve(port: int, open_browser: bool) -> None:
    """Listen on localhost until the process is stopped."""
    server = ThreadingHTTPServer((HOST, port), Handler)
    url = f"http://{HOST}:{port}"
    print(f"Dashboard: {url}", flush=True)
    if open_browser:
        threading.Timer(0.4, lambda: webbrowser.open(url)).start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("Stopper dashboard.", flush=True)
    finally:
        server.server_close()


def main() -> None:
    """Start the dashboard, moving to the next port if 8765 is taken."""
    open_browser = os.getenv("DASHBOARD_NO_BROWSER") != "1"
    last_error: OSError | None = None
    for port in range(8765, 8771):
        try:
            serve(port, open_browser)
            return
        except OSError as exc:
            last_error = exc
            print(f"Port {port} er optaget.", flush=True)
    raise SystemExit(f"Kunne ikke starte dashboard: {last_error}")


if __name__ == "__main__":
    main()
