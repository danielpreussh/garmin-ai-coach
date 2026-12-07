"""Local MCP server for Garmin Connect.

All tools are read-only except the workout tools (garmin_create_running_workout, garmin_schedule_workout,
garmin_unschedule_workout, garmin_reschedule_workout, garmin_delete_workout), which only ever touch
workouts named 'DP 5K: ...'."""

import os
import threading
from datetime import datetime, timedelta
from functools import cache
from typing import Any

from garminconnect import Garmin
from garminconnect.exceptions import GarminConnectAuthenticationError
from mcp.server.fastmcp import FastMCP

from garmin_mcp import compact, vo2max, workouts

server = FastMCP("Garmin Connect")
_client_lock = threading.Lock()


def _get_client() -> Garmin:
    """Load saved Garmin tokens once and reuse the authenticated client."""
    with _client_lock:
        return _load_client()


@cache
def _load_client() -> Garmin:
    tokenstore = os.getenv("GARMINTOKENS", "~/.garminconnect")
    client = Garmin()
    try:
        client.login(tokenstore=tokenstore)
    except GarminConnectAuthenticationError as exc:
        raise RuntimeError(
            "Garmin authentication failed. Run "
            "'python -m garmin_mcp.login' once to create the local token "
            "store, or set GARMINTOKENS to its path."
        ) from exc
    return client


def _date_or_today(cdate: str | None) -> str:
    return cdate or datetime.now().astimezone().date().isoformat()


@server.tool()
def garmin_daily_summary(cdate: str | None = None) -> dict[str, Any]:
    """Get Garmin's daily activity and health summary for a date (YYYY-MM-DD)."""
    return _get_client().get_user_summary(_date_or_today(cdate))


@server.tool()
def garmin_heart_rates(cdate: str | None = None) -> dict[str, Any]:
    """Get daily heart-rate data for a date (YYYY-MM-DD)."""
    return _get_client().get_heart_rates(_date_or_today(cdate))


@server.tool()
def garmin_sleep(cdate: str | None = None) -> dict[str, Any]:
    """Get full sleep data for a date (YYYY-MM-DD). Large (~200 KB); prefer garmin_sleep_summary."""
    return _get_client().get_sleep_data(_date_or_today(cdate))


@server.tool()
def garmin_steps(cdate: str | None = None) -> list[dict[str, Any]]:
    """Get daily step data for a date (YYYY-MM-DD)."""
    return _get_client().get_steps_data(_date_or_today(cdate))


@server.tool()
def garmin_stress(cdate: str | None = None) -> dict[str, Any]:
    """Get daily stress data for a date (YYYY-MM-DD)."""
    return _get_client().get_stress_data(_date_or_today(cdate))


@server.tool()
def garmin_activities(start: int = 0, limit: int = 10) -> dict[str, Any] | list[Any]:
    """List recent activities; start is an offset and limit must be 1-20."""
    if isinstance(start, bool) or not isinstance(start, int) or start < 0:
        raise ValueError("start must be a non-negative integer")
    if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 20:
        raise ValueError("limit must be an integer between 1 and 20")
    return _get_client().get_activities(start=start, limit=limit)


@server.tool()
def garmin_devices() -> list[dict[str, Any]]:
    """List devices connected to this Garmin Connect account."""
    return _get_client().get_devices()


@server.tool()
def garmin_sleep_summary(cdate: str | None = None) -> dict[str, Any] | None:
    """Compact sleep for a date (YYYY-MM-DD): score, durations, stages, overnight HRV, resting HR, Body Battery change."""
    day = compact.parse_date(cdate, "cdate").isoformat()
    return compact.compact_sleep(_get_client().get_sleep_data(day))


@server.tool()
def garmin_hrv(cdate: str | None = None, history_days: int = 0) -> dict[str, Any] | None:
    """Last night's HRV for a date (YYYY-MM-DD): average, 5-min high, weekly average, status and baseline.

    history_days (0-28) adds one compact row per earlier day for trend checks.
    """
    if isinstance(history_days, bool) or not isinstance(history_days, int) or not 0 <= history_days <= 28:
        raise ValueError("history_days must be an integer between 0 and 28")
    day = compact.parse_date(cdate, "cdate")
    client = _get_client()
    history = None
    if history_days:
        first = (day - timedelta(days=history_days)).isoformat()
        history = client.get_hrv_data_range(first, day.isoformat())
    return compact.compact_hrv(client.get_hrv_data(day.isoformat()), history)


@server.tool()
def garmin_training_readiness(cdate: str | None = None) -> dict[str, Any] | None:
    """Morning training readiness for a date (YYYY-MM-DD): score, level, recovery time and factor breakdown."""
    day = compact.parse_date(cdate, "cdate").isoformat()
    client = _get_client()
    try:
        result = compact.compact_readiness(client.get_morning_training_readiness(day))
    except Exception:  # Garmin sometimes has no morning entry; fall back below.
        result = None
    if result is None:
        result = compact.compact_readiness(client.get_training_readiness(day))
    return result


@server.tool()
def garmin_training_status(cdate: str | None = None) -> dict[str, Any] | None:
    """Training status for a date (YYYY-MM-DD): status, acute/chronic load, ACWR, load focus and VO2 max."""
    day = compact.parse_date(cdate, "cdate").isoformat()
    return compact.compact_training_status(_get_client().get_training_status(day))


@server.tool()
def garmin_body_battery(start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
    """Body Battery per day for start..end (YYYY-MM-DD, max 31 days, default today): charged, drained, high/low, events."""
    first, last = compact.date_range(start, end, max_days=31)
    return compact.compact_body_battery(_get_client().get_body_battery(first, last))


@server.tool()
def garmin_activity_details(activity_id: int, km_splits: bool = True) -> dict[str, Any] | None:
    """One activity's summary, laps (distance, time, pace, HR, cadence, elevation) and HR-zone time.

    km_splits adds per-kilometre splits computed from the per-second data
    (one extra request); set it to false for a faster, smaller result.
    """
    if isinstance(activity_id, bool) or not isinstance(activity_id, int) or activity_id <= 0:
        raise ValueError("activity_id must be a positive integer")
    client = _get_client()
    activity = client.get_activity(activity_id)
    splits = client.get_activity_splits(activity_id)
    try:
        zones = client.get_activity_hr_in_timezones(activity_id)
    except Exception:  # HR zones are optional, e.g. for activities without HR.
        zones = None
    result = compact.compact_activity_details(activity, splits, zones)
    if result is not None and km_splits and result["summary"]["distanceKm"]:
        try:
            details = client.get_activity_details(activity_id, maxchart=10000, maxpoly=0)
            result["kmSplits"] = compact.km_splits(details)
        except Exception as exc:  # Laps are still useful without km splits.
            result["kmSplits"] = None
            result["kmSplitsError"] = type(exc).__name__
    return result


@server.tool()
def garmin_activities_by_date(
    start: str | None = None,
    end: str | None = None,
    activity_type: str | None = None,
) -> list[dict[str, Any]]:
    """Compact activities between start and end (YYYY-MM-DD, max 366 days, default today), optionally by type.

    activity_type is a Garmin type key such as 'running', 'cycling' or 'strength_training'.
    At most the 100 most recent matches are returned, oldest first.
    """
    first, last = compact.date_range(start, end, max_days=366)
    kind = compact.validate_activity_type(activity_type)
    return compact.compact_activities(_get_client().get_activities_by_date(first, last, kind))


@server.tool()
def garmin_personal_records() -> list[dict[str, Any]]:
    """Garmin's all-time personal records (run, ride, swim) with value, pace/speed, date and activity.

    Corrections from record_overrides.json are applied; such rows have overridden=true,
    a note, and Garmin's original value in garminDisplay.
    """
    rows = compact.compact_personal_records(_get_client().get_personal_record())
    return compact.apply_record_overrides(rows, compact.load_record_overrides())


@server.tool()
def garmin_vo2max_history(start: str | None = None, end: str | None = None) -> dict[str, Any]:
    """Daily VO2max history for running and cycling between start and end (YYYY-MM-DD).

    Defaults to the last 365 days; at most 6 years per call. Only days where Garmin
    stored a value are listed. One-off spikes (e.g. 45 between two 52s) are moved to
    removedSpikes. Each sport has values, latest, peak and count.
    """
    today = datetime.now().astimezone().date()
    last = datetime.strptime(end, "%Y-%m-%d").date() if end else today
    first = datetime.strptime(start, "%Y-%m-%d").date() if start else last - timedelta(days=365)
    if first > last:
        raise ValueError("start must be on or before end")
    if (last - first).days > 6 * 366:
        raise ValueError("range is limited to 6 years")
    result = vo2max.compact_history(vo2max.fetch_range(_get_client(), first, last))
    result["start"], result["end"] = first.isoformat(), last.isoformat()
    return result


@server.tool()
def garmin_fitness_age(cdate: str | None = None) -> dict[str, Any] | None:
    """Garmin fitness age for a date (default today): chronological, fitness and achievable age plus the inputs
    (resting HR, BMI, vigorous days and minutes per week)."""
    day = _date_or_today(cdate)
    datetime.strptime(day, "%Y-%m-%d")
    return vo2max.fitness_age(_get_client().get_fitnessage_data(day))


# ---------------------------------------------------------------- workout write tools (DP 5K: only)

def _workout_name(client: Garmin, workout_id: int) -> str:
    return str((client.get_workout_by_id(workout_id) or {}).get("workoutName") or "")


def _require_dp_workout(client: Garmin, workout_id: int) -> str:
    name = _workout_name(client, workout_id)
    if not workouts.is_dp_workout(name):
        raise ValueError(f"workout {workout_id} is not a '{workouts.PREFIX}' workout; refusing to change it")
    return name


def _require_dp_scheduled(client: Garmin, scheduled_id: int) -> dict[str, Any]:
    raw = client.get_scheduled_workout_by_id(scheduled_id) or {}
    workout = raw.get("workout") or {}
    name = workout.get("workoutName") or raw.get("title") or ""
    if not workouts.is_dp_workout(name):
        raise ValueError(f"scheduled workout {scheduled_id} is not a '{workouts.PREFIX}' workout; refusing to change it")
    return {"scheduledWorkoutId": scheduled_id, "workoutId": workout.get("workoutId") or raw.get("workoutId"),
            "date": str(raw.get("date") or raw.get("calendarDate") or "")[:10] or None, "name": name}


def _scheduled_id(result: Any) -> int | None:
    if isinstance(result, dict):
        return result.get("workoutScheduleId") or result.get("scheduledWorkoutId") or result.get("id")
    return None


@server.tool()
def garmin_create_running_workout(name: str, steps: list[dict[str, Any]], description: str | None = None) -> dict[str, Any]:
    """WRITE: create a structured running workout in Garmin Connect (not scheduled). The name is prefixed 'DP 5K:'.

    steps: list of
      {"type": "warmup"|"interval"|"recovery"|"cooldown"|"rest",
       exactly one of "distance_m", "distance_km", "duration_s", "lap_button": true,
       optional target "pace": "3:24-3:32" (min/km range or "3:28") | "hr": [low, high] bpm | "hr_zone": 1-5,
       optional "description"}
      or {"type": "repeat", "times": 6, "steps": [...]} (one nesting level).
    Returns workoutId and a readable step list.
    """
    payload = workouts.build_running_workout(name, steps, description)
    created = _get_client().upload_workout(payload) or {}
    summary = workouts.summarize_workout({**payload, **{k: v for k, v in created.items() if k == "workoutId"}})
    return summary


@server.tool()
def garmin_schedule_workout(workout_id: int, date: str) -> dict[str, Any]:
    """WRITE: put an existing 'DP 5K:' workout on the Garmin calendar on date (YYYY-MM-DD); it syncs to the watch."""
    wid = workouts.positive_id(workout_id, "workout_id")
    day = workouts.parse_date(date).isoformat()
    client = _get_client()
    name = _require_dp_workout(client, wid)
    result = client.schedule_workout(wid, day)
    return {"workoutId": wid, "name": name, "date": day, "scheduledWorkoutId": _scheduled_id(result)}


@server.tool()
def garmin_unschedule_workout(scheduled_workout_id: int) -> dict[str, Any]:
    """WRITE: remove a scheduled 'DP 5K:' workout from the calendar (the workout itself is kept)."""
    sid = workouts.positive_id(scheduled_workout_id, "scheduled_workout_id")
    client = _get_client()
    info = _require_dp_scheduled(client, sid)
    client.unschedule_workout(sid)
    return {**info, "unscheduled": True}


@server.tool()
def garmin_reschedule_workout(scheduled_workout_id: int, new_date: str) -> dict[str, Any]:
    """WRITE: move a scheduled 'DP 5K:' workout to new_date (YYYY-MM-DD): schedules the new date, then removes the old one."""
    sid = workouts.positive_id(scheduled_workout_id, "scheduled_workout_id")
    day = workouts.parse_date(new_date, "new_date").isoformat()
    client = _get_client()
    info = _require_dp_scheduled(client, sid)
    if not info["workoutId"]:
        raise ValueError("could not find the workout behind this scheduled entry")
    result = client.schedule_workout(int(info["workoutId"]), day)
    client.unschedule_workout(sid)
    return {"workoutId": info["workoutId"], "name": info["name"], "from": info["date"], "to": day,
            "scheduledWorkoutId": _scheduled_id(result)}


@server.tool()
def garmin_list_scheduled_workouts(start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
    """Scheduled workouts on the Garmin calendar between start and end (YYYY-MM-DD; default today + 28 days, max 1 year).
    Read-only. dp5k marks workouts created by these tools."""
    today = datetime.now().astimezone().date()
    first = workouts.parse_date(start, "start") if start else today
    last = workouts.parse_date(end, "end") if end else first + timedelta(days=28)
    if first > last:
        raise ValueError("start must be on or before end")
    if (last - first).days > 366:
        raise ValueError("range is limited to 1 year")
    client = _get_client()
    months = [client.get_scheduled_workouts(y, m) for y, m in workouts.months_between(first, last)]
    return workouts.compact_scheduled(months, first, last)


@server.tool()
def garmin_delete_workout(workout_id: int) -> dict[str, Any]:
    """WRITE: delete a 'DP 5K:' workout from the Garmin workout library (also removes its calendar entries)."""
    wid = workouts.positive_id(workout_id, "workout_id")
    client = _get_client()
    name = _require_dp_workout(client, wid)
    client.delete_workout(wid)
    return {"workoutId": wid, "name": name, "deleted": True}


def main() -> None:
    """Run the MCP server over standard input/output."""
    server.run(transport="stdio")


if __name__ == "__main__":
    main()
