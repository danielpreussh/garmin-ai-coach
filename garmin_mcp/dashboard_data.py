"""Turn Garmin Connect payloads into a personal training dashboard.

Relative effort follows the Edwards heart-rate zone model: one minute in
zone N counts as N points. Fitness is a 42-day average of that load, fatigue a
7-day average, and form is the difference (a Banister-style impulse-response
model), computed here from Garmin data.
"""

from __future__ import annotations

import os
import math
import re
import json
import sys
from itertools import combinations, permutations
from functools import lru_cache
from datetime import date, datetime, timedelta, timezone
from typing import Any
from urllib.parse import urlencode
from urllib.request import urlopen

from garmin_mcp.compact import (
    activity_url,
    apply_record_overrides,
    clock,
    compact_personal_records,
    excluded_activity_ids,
    parse_record_value,
    record_rate,
)

HISTORY_DAYS = 126
# TILPAS: din rigtige max puls (miljoevariabel MAX_HR). Garmins auto-max er ofte for lav.
MAX_HR = int(os.getenv("MAX_HR", "190"))
FITNESS_TAU = 42
FATIGUE_TAU = 7
MATCH_TOLERANCE = 0.04

SPORTS: dict[str, dict[str, str]] = {
    "running": {"label": "Løb", "kind": "run"},
    "trail_running": {"label": "Trail", "kind": "run"},
    "treadmill_running": {"label": "Løbebånd", "kind": "run"},
    "cycling": {"label": "Cykling", "kind": "ride"},
    "road_biking": {"label": "Cykling", "kind": "ride"},
    "mountain_biking": {"label": "MTB", "kind": "ride"},
    "virtual_ride": {"label": "Indendørs cykling", "kind": "ride"},
    "gravel_cycling": {"label": "Gravel", "kind": "ride"},
    "strength_training": {"label": "Styrke", "kind": "gym"},
    "walking": {"label": "Gang", "kind": "walk"},
    "hiking": {"label": "Vandring", "kind": "walk"},
    "swimming": {"label": "Svømning", "kind": "swim"},
    "lap_swimming": {"label": "Svømning", "kind": "swim"},
}

SPLITS = (
    ("fastestSplit_1000", "1 km", 1000),
    ("fastestSplit_1609", "1 mile", 1609),
    ("fastestSplit_5000", "5 km", 5000),
    ("fastestSplit_10000", "10 km", 10000),
)

HR_ZONE_NAMES = (
    "Udholdenhed",
    "Moderat",
    "Tempo",
    "Tærskel",
    "Anaerob",
)
POWER_ZONE_NAMES = (
    "Restitution",
    "Udholdenhed",
    "Tempo",
    "Tærskel",
    "VO2",
)
PACE_ZONE_NAMES = HR_ZONE_NAMES

PHRASES = {
    "PRODUCTIVE": "Produktiv",
    "MAINTAINING": "Vedligeholder",
    "RECOVERY": "Restitution",
    "UNPRODUCTIVE": "Uproduktiv",
    "DETRAINING": "Formtab",
    "OVERREACHING": "Overbelastet",
    "PEAKING": "Topform",
    "STRAINED": "Presset",
}

HRV_RANGE_DAYS = 360
HRV_LABELS = {
    "BALANCED": "Balanceret",
    "UNBALANCED": "Ubalanceret",
    "LOW": "Lav",
    "POOR": "Lav",
    "NONE": "Ingen",
}
_DEVICE_NAME_KEYS = (
    "productDisplayName",
    "deviceDisplayName",
    "displayName",
    "deviceName",
    "productName",
)


def num(value: Any) -> float:
    """Return a finite float, or 0 for missing and non-numeric values."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return 0.0
    if not math.isfinite(value):
        return 0.0
    return float(value)


def relative_effort(zone_seconds: list[float]) -> int:
    """Edwards points: minutes in zone N contribute N points."""
    total = 0.0
    for index, seconds in enumerate(zone_seconds[:5], start=1):
        total += max(num(seconds), 0.0) / 60.0 * index
    return int(round(total))


def banister_effort(
    duration_s: float,
    average_hr: float,
    resting_hr: float,
    max_hr: float,
) -> int:
    """Fallback relative effort when an activity has no zone times."""
    span = max_hr - resting_hr
    if duration_s <= 0 or average_hr <= 0 or span <= 1:
        return 0
    reserve = min(max((average_hr - resting_hr) / span, 0.0), 1.0)
    minutes = duration_s / 60.0
    trimp = minutes * reserve * 0.64 * math.exp(1.92 * reserve)
    return int(round(trimp))


def training_load(activity: dict[str, Any], resting_hr: float = 50) -> float:
    """Prefer Garmin's activity load; otherwise use heart-rate-reserve TRIMP."""
    garmin = num(activity.get("garminLoad"))
    if garmin > 0:
        return round(garmin, 1)
    return float(banister_effort(
        num(activity.get("moving")) or num(activity.get("duration")),
        num(activity.get("averageHr")),
        resting_hr,
        MAX_HR,
    ))


def form_label(form: float) -> str:
    """Name the freshness band the way a training chart would."""
    if form >= 15:
        return "Frisk"
    if form >= 5:
        return "Oplagt"
    if form >= -10:
        return "I balance"
    if form >= -25:
        return "Trænet"
    return "Slidt"


def fitness_series(
    daily_loads: list[tuple[date, float]],
) -> list[dict[str, Any]]:
    """Impulse-response fitness, fatigue, and form for each day."""
    fitness = 0.0
    fatigue = 0.0
    rows: list[dict[str, Any]] = []
    for day, load in daily_loads:
        fitness = fitness + (load - fitness) / FITNESS_TAU
        fatigue = fatigue + (load - fatigue) / FATIGUE_TAU
        form = fitness - fatigue
        rows.append(
            {
                "date": day.isoformat(),
                "load": round(load, 1),
                "fitness": round(fitness, 1),
                "fatigue": round(fatigue, 1),
                "form": round(form, 1),
            }
        )
    return rows


def chart_rows(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the spin-up so a curve that starts at zero is not the story."""
    if len(rows) > 70:
        return rows[42:]
    if len(rows) > 30:
        return rows[14:]
    return rows


def week_start(day: date) -> date:
    """Monday of the week that contains day."""
    return day - timedelta(days=day.weekday())


def percentile(values: list[float], fraction: float) -> float | None:
    """Linear percentile. fraction is between 0 and 1."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = (len(ordered) - 1) * fraction
    low = math.floor(position)
    high = math.ceil(position)
    if low == high:
        return ordered[low]
    weight = position - low
    return ordered[low] + (ordered[high] - ordered[low]) * weight


def _sport(type_key: str | None) -> dict[str, str]:
    return SPORTS.get(type_key or "", {"label": (type_key or "Aktivitet").replace("_", " ").title(), "kind": "other"})


def _parse_start(value: Any) -> datetime | None:
    if not isinstance(value, str) or len(value) < 16:
        return None
    try:
        return datetime.strptime(value[:19], "%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


@lru_cache(maxsize=512)
def historical_weather(day: str, hour: int, latitude: float, longitude: float) -> dict[str, Any] | None:
    """Fetch hourly historical weather; coordinates are request-only and never returned."""
    if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
        return None
    query = urlencode({
        "latitude": latitude,
        "longitude": longitude,
        "start_date": day,
        "end_date": day,
        "hourly": "temperature_2m,relative_humidity_2m,wind_speed_10m",
        "timezone": "auto",
    })
    payload = None
    for attempt in range(3):
        try:
            with urlopen(f"https://archive-api.open-meteo.com/v1/archive?{query}", timeout=15 + 10 * attempt) as response:
                payload = json.loads(response.read().decode("utf-8"))
            break
        except Exception as exc:  # weather is optional: retry, then skip silently
            if attempt == 2:
                print(f"weather skipped {day}: {type(exc).__name__}", file=sys.stderr)
                return None
    hourly = payload.get("hourly") if isinstance(payload, dict) else None
    times = hourly.get("time") if isinstance(hourly, dict) else None
    if not isinstance(times, list) or not times:
        return None
    index = min(range(len(times)), key=lambda i: abs(int(str(times[i])[-5:-3]) - hour))

    def reading(field: str) -> float | None:
        values = hourly.get(field)
        if not isinstance(values, list) or index >= len(values):
            return None
        value = num(values[index])
        return round(value, 1) if value else (0.0 if values[index] == 0 else None)

    result = {
        "temperatureC": reading("temperature_2m"),
        "humidityPct": reading("relative_humidity_2m"),
        "windKmh": reading("wind_speed_10m"),
    }
    return result if any(value is not None for value in result.values()) else None


def normalize_activity(raw: dict[str, Any], resting_hr: float) -> dict[str, Any] | None:
    """Keep the fields the dashboard shows and drop account identifiers."""
    started = _parse_start(raw.get("startTimeLocal"))
    if started is None:
        return None
    type_key = (raw.get("activityType") or {}).get("typeKey") or "other"
    sport = _sport(type_key)
    zones = [num(raw.get(f"hrTimeInZone_{index}")) for index in range(1, 6)]
    power_zones = [num(raw.get(f"powerTimeInZone_{index}")) for index in range(1, 6)]
    effort = relative_effort(zones)
    duration = num(raw.get("duration"))
    moving = num(raw.get("movingDuration")) or duration
    if effort == 0:
        effort = banister_effort(
            moving or duration,
            num(raw.get("averageHR")),
            resting_hr or 50,
            max(num(raw.get("maxHR")), 185),
        )
    splits = []
    for _field, label, meters in SPLITS:
        seconds = num(raw.get(_field))
        if seconds > 0:
            splits.append(
                {
                    "label": label,
                    "meters": meters,
                    "seconds": round(seconds, 1),
                    "pace": round(seconds / (meters / 1000), 1),
                }
            )
    distance = num(raw.get("distance"))
    speed = num(raw.get("averageSpeed"))
    pace = (1000 / speed) if speed > 0.4 and sport["kind"] in {"run", "walk"} else None
    return {
        "id": raw.get("activityId"),
        "name": raw.get("activityName") or sport["label"],
        "type": type_key,
        "sport": sport["kind"],
        "sportLabel": sport["label"],
        "date": started.date().isoformat(),
        "time": started.strftime("%H:%M"),
        "start": started.strftime("%Y-%m-%dT%H:%M:%S"),
        "distance": round(distance, 1),
        "duration": round(duration, 1),
        "moving": round(moving, 1),
        "elevation": round(num(raw.get("elevationGain")), 1),
        "averageHr": round(num(raw.get("averageHR")), 0) or None,
        "maxHr": round(num(raw.get("maxHR")), 0) or None,
        "calories": round(num(raw.get("calories")), 0) or None,
        "normPower": round(num(raw.get("normPower")), 0) or None,
        "avgPower": round(num(raw.get("avgPower")), 0) or None,
        "maxPower": round(num(raw.get("maxPower")), 0) or None,
        "aerobic": round(num(raw.get("aerobicTrainingEffect")), 1) or None,
        "anaerobic": round(num(raw.get("anaerobicTrainingEffect")), 1) or None,
        "garminLoad": round(num(raw.get("activityTrainingLoad")), 0) or None,
        "trainingLoad": training_load({
            "garminLoad": raw.get("activityTrainingLoad"),
            "moving": moving,
            "duration": duration,
            "averageHr": raw.get("averageHR"),
            "maxHr": raw.get("maxHR"),
        }, resting_hr),
        "vo2": round(num(raw.get("vO2MaxValue")), 1) or None,
        "pace": round(pace, 1) if pace else None,
        "relativeEffort": effort,
        "hrZones": [round(seconds, 1) for seconds in zones],
        "powerZones": [round(seconds, 1) for seconds in power_zones],
        "splits": splits,
        "place": raw.get("locationName") if isinstance(raw.get("locationName"), str) else None,
    }


def _sum_zones(activities: list[dict[str, Any]], key: str, names: tuple[str, ...]) -> list[dict[str, Any]]:
    totals = [0.0] * len(names)
    for activity in activities:
        zones = activity.get(key) or []
        for index, name in enumerate(names):
            if index < len(zones):
                totals[index] += num(zones[index])
    return [
        {"zone": index + 1, "name": name, "seconds": round(seconds, 1)}
        for index, (name, seconds) in enumerate(zip(names, totals, strict=True))
    ]


def pace_zones(activities: list[dict[str, Any]], threshold_pace: float | None) -> dict[str, Any]:
    """Bin runs by average pace against an estimated threshold pace."""
    names = PACE_ZONE_NAMES
    totals = [0.0] * len(names)
    if not threshold_pace or threshold_pace <= 0:
        return {"thresholdPace": None, "zones": _empty_zones(names)}
    # Bounds are pace / threshold pace. Lower is faster.
    edges = (0.95, 1.03, 1.12, 1.25)
    for activity in activities:
        if activity["sport"] != "run" or not activity.get("pace"):
            continue
        ratio = activity["pace"] / threshold_pace
        if ratio <= edges[0]:
            bucket = 4
        elif ratio <= edges[1]:
            bucket = 3
        elif ratio <= edges[2]:
            bucket = 2
        elif ratio <= edges[3]:
            bucket = 1
        else:
            bucket = 0
        totals[bucket] += num(activity.get("moving"))
    return {
        "thresholdPace": round(threshold_pace, 1),
        "zones": [
            {"zone": index + 1, "name": name, "seconds": round(seconds, 1)}
            for index, (name, seconds) in enumerate(zip(names, totals, strict=True))
        ],
    }


def _empty_zones(names: tuple[str, ...]) -> list[dict[str, Any]]:
    return [{"zone": index + 1, "name": name, "seconds": 0} for index, name in enumerate(names)]


def threshold_pace(activities: list[dict[str, Any]]) -> float | None:
    """Threshold pace from the fastest 10 km split, else the fastest 5 km."""
    for label, divisor in (("10 km", 10), ("5 km", 5)):
        times = [
            split["seconds"]
            for activity in activities
            for split in activity["splits"]
            if split["label"] == label and split["seconds"] > 0
        ]
        if times:
            return min(times) / divisor
    return None


def running_threshold_power(activities: list[dict[str, Any]]) -> float | None:
    """High sustained running power, used as a local threshold estimate."""
    samples = [
        float(activity["normPower"])
        for activity in activities
        if activity["sport"] == "run"
        and activity.get("normPower")
        and activity.get("moving", 0) >= 20 * 60
    ]
    value = percentile(samples, 0.9)
    if value is None or value < 100:
        return None
    return round(value, 0)


def best_efforts(activities: list[dict[str, Any]], today: date) -> list[dict[str, Any]]:
    """Fastest split in the whole window and in the last eight weeks."""
    recent_from = today - timedelta(days=56)
    efforts = []
    for _field, label, meters in SPLITS:
        candidates = []
        for activity in activities:
            split = next((item for item in activity["splits"] if item["label"] == label), None)
            if split:
                candidates.append((split, activity))
        if not candidates:
            continue
        best_split, best_activity = min(candidates, key=lambda item: item[0]["seconds"])
        recent = [item for item in candidates if date.fromisoformat(item[1]["date"]) >= recent_from]
        recent_best = min(recent, key=lambda item: item[0]["seconds"]) if recent else None
        efforts.append(
            {
                "label": label,
                "meters": meters,
                "seconds": best_split["seconds"],
                "pace": best_split["pace"],
                "date": best_activity["date"],
                "name": best_activity["name"],
                "recentSeconds": recent_best[0]["seconds"] if recent_best else None,
                "recentPace": recent_best[0]["pace"] if recent_best else None,
                "recentDate": recent_best[1]["date"] if recent_best else None,
            }
        )
    return efforts


def matched_activities(
    activities: list[dict[str, Any]],
    sport: str = "run",
    tolerance: float = MATCH_TOLERANCE,
    limit: int = 4,
) -> list[dict[str, Any]]:
    """Group repeats of almost the same distance."""
    pool = [
        activity
        for activity in activities
        if activity["sport"] == sport and activity["distance"] >= 3000 and activity.get("pace")
    ]
    pool.sort(key=lambda activity: activity["distance"])
    groups: list[list[dict[str, Any]]] = []
    for activity in pool:
        placed = False
        for group in groups:
            center = sorted(item["distance"] for item in group)[len(group) // 2]
            if center > 0 and abs(activity["distance"] - center) / center <= tolerance:
                group.append(activity)
                placed = True
                break
        if not placed:
            groups.append([activity])
    kept = [group for group in groups if len(group) >= 2]
    kept.sort(key=len, reverse=True)
    payload = []
    for group in kept[:limit]:
        ordered = sorted(group, key=lambda activity: activity["start"])
        distances = [activity["distance"] for activity in ordered]
        payload.append(
            {
                "sport": sport,
                "count": len(ordered),
                "distance": round(sorted(distances)[len(distances) // 2], 0),
                "activities": [
                    {
                        "id": activity["id"],
                        "name": activity["name"],
                        "date": activity["date"],
                        "distance": activity["distance"],
                        "pace": activity["pace"],
                        "relativeEffort": activity["relativeEffort"],
                        "elevation": activity["elevation"],
                    }
                    for activity in ordered
                ],
            }
        )
    return payload


_INTERVAL_STRUCTURE = re.compile(
    r"(?<!\d)(\d{1,2})\s*[x×]\s*(\d+(?:[.,]\d+)?)\s*(km|m|min|minutes?)?\b",
    re.IGNORECASE,
)


def similar_session_comparisons(activities: list[dict[str, Any]]) -> dict[Any, dict[str, Any]]:
    """Compare each structured quality run with its closest earlier matching structure."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for activity in activities:
        if activity.get("sport") != "run":
            continue
        match = _INTERVAL_STRUCTURE.search(str(activity.get("name") or ""))
        if not match:
            continue
        count, amount, unit = match.groups()
        amount_value = float(amount.replace(",", "."))
        unit_key = (unit or "").lower()
        if unit_key == "m" and amount_value >= 100:
            amount_value /= 1000
            unit_key = "km"
        elif unit_key.startswith("min"):
            unit_key = "min"
        signature = f"{int(count)}x{amount_value:g}{unit_key}"
        groups.setdefault(signature, []).append(activity)
    comparisons = {}
    for signature, group in groups.items():
        ordered = sorted(group, key=lambda row: row.get("start") or row.get("date") or "")
        for index in range(1, len(ordered)):
            current, previous = ordered[index], ordered[index - 1]
            pace_now, pace_before = num(current.get("pace")), num(previous.get("pace"))
            hr_now, hr_before = num(current.get("averageHr")), num(previous.get("averageHr"))
            comparisons[current.get("id")] = {
                "structure": signature,
                "previousDate": previous.get("date"),
                "previousName": previous.get("name"),
                "pace": current.get("pace"),
                "previousPace": previous.get("pace"),
                "paceDelta": round(pace_now - pace_before, 1) if pace_now and pace_before else None,
                "averageHr": current.get("averageHr"),
                "previousAverageHr": previous.get("averageHr"),
                "heartRateDelta": round(hr_now - hr_before) if hr_now and hr_before else None,
            }
    return comparisons


def weight_history(payload: Any) -> list[dict[str, Any]]:
    """Normalize Garmin weigh-ins to dated kilograms for the dashboard chart."""
    if isinstance(payload, dict):
        rows = payload.get("dateWeightList") or payload.get("dailyWeightSummaries") or []
    else:
        rows = payload
    result: dict[str, float] = {}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        day = row.get("calendarDate") or row.get("date")
        if not isinstance(day, str):
            continue
        try:
            day = date.fromisoformat(day[:10]).isoformat()
        except ValueError:
            continue
        value = num(row.get("weightInGrams")) or num(row.get("weight"))
        if value > 300:
            value /= 1000
        if 20 <= value <= 400:
            result[day] = round(value, 1)
    return [{"date": day, "value": result[day]} for day in sorted(result)]


def _daily_map(activities: list[dict[str, Any]]) -> dict[date, dict[str, float]]:
    days: dict[date, dict[str, float]] = {}
    for activity in activities:
        day = date.fromisoformat(activity["date"])
        bucket = days.setdefault(day, {"load": 0.0, "distance": 0.0, "moving": 0.0, "count": 0.0})
        bucket["load"] += activity.get("trainingLoad", activity["relativeEffort"])
        bucket["distance"] += activity["distance"]
        bucket["moving"] += activity["moving"]
        bucket["count"] += 1
    return days


def weekly_report(activities: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Summarize the last complete Monday-to-Sunday running week and set one focus."""
    current_monday = week_start(today)
    start = current_monday - timedelta(days=7)
    end = current_monday - timedelta(days=1)
    runs = [
        activity for activity in activities
        if activity.get("sport") == "run"
        and isinstance(activity.get("date"), str)
        and start.isoformat() <= activity["date"] <= end.isoformat()
    ]
    distance = sum(num(activity.get("distance")) for activity in runs)
    moving = sum(num(activity.get("moving")) or num(activity.get("duration")) for activity in runs)
    weighted_hr = [
        (num(activity.get("averageHr")), num(activity.get("moving")) or num(activity.get("duration")))
        for activity in runs if num(activity.get("averageHr")) > 0
    ]
    hr_seconds = sum(seconds for _hr, seconds in weighted_hr)
    average_hr = sum(hr * seconds for hr, seconds in weighted_hr) / hr_seconds if hr_seconds else None
    hard = sum(
        1 for activity in runs
        if num(activity.get("distance")) < 16000
        and (num(activity.get("aerobic")) >= 3.5 or num(activity.get("anaerobic")) >= 2)
    )
    if not runs:
        focus = "Skab kontinuitet med rolige ture, før du øger intensiteten."
    elif hard == 0:
        focus = "Læg ét kontrolleret kvalitetspas ind, hvis kroppen føles frisk."
    elif hard >= 3:
        focus = "Hold næste uge til højst to hårde pas med rolige dage imellem."
    else:
        focus = "Hold løbemængden stabil, og giv kvalitetspassene rolige dage omkring sig."
    return {
        "start": start.isoformat(),
        "end": end.isoformat(),
        "km": round(distance / 1000, 1),
        "moving": round(moving),
        "runs": len(runs),
        "hardSessions": hard,
        "averageHr": round(average_hr) if average_hr else None,
        "focus": focus,
    }


def injury_risk(activities: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """Flag abrupt running-volume increases and hard sessions on adjacent days."""
    current_start = today - timedelta(days=6)
    baseline_start = today - timedelta(days=34)
    baseline_end = today - timedelta(days=7)

    def kilometers(start: date, end: date) -> float:
        return sum(
            num(activity.get("distance")) / 1000
            for activity in activities
            if activity.get("sport") == "run"
            and isinstance(activity.get("date"), str)
            and start.isoformat() <= activity["date"] <= end.isoformat()
        )

    current_km = kilometers(current_start, today)
    baseline_week_km = kilometers(baseline_start, baseline_end) / 4
    increase = (current_km / baseline_week_km - 1) * 100 if baseline_week_km > 0 else None
    hard_days = set()
    for activity in activities:
        if activity.get("sport") != "run" or not isinstance(activity.get("date"), str):
            continue
        try:
            day = date.fromisoformat(activity["date"])
        except ValueError:
            continue
        if current_start <= day <= today and (
            num(activity.get("aerobic")) >= 3.5 or num(activity.get("anaerobic")) >= 2
        ):
            hard_days.add(day)
    consecutive = any(day + timedelta(days=1) in hard_days for day in hard_days)
    reasons = []
    if increase is not None and increase >= 15:
        reasons.append("Løbemængden er steget mindst 15 % over gennemsnittet for de foregående fire uger.")
    elif increase is not None and increase >= 10:
        reasons.append("Løbemængden er steget 10–15 % over gennemsnittet for de foregående fire uger.")
    if consecutive:
        reasons.append("Der ligger hårde løbepas på to dage i træk.")
    level = "red" if consecutive or (increase is not None and increase >= 15) else (
        "yellow" if reasons else "green"
    )
    return {
        "level": level,
        "weeklyKm": round(current_km, 1),
        "fourWeekAverageKm": round(baseline_week_km, 1),
        "increasePct": round(increase, 1) if increase is not None else None,
        "consecutiveHardDays": consecutive,
        "reasons": reasons,
    }


def adaptive_week_proposal(
    sessions: list[dict[str, Any]],
    today: date,
    hrv_status: str | None,
) -> dict[str, Any] | None:
    """Build a safe five-run-day reshuffle when a workout was missed or HRV is low."""
    monday = week_start(today)
    sunday = monday + timedelta(days=6)
    week = [
        dict(session) for session in sessions
        if isinstance(session.get("date"), str)
        and monday.isoformat() <= session["date"] <= sunday.isoformat()
        and session.get("type") in RUN_PLAN_TYPES
    ]
    missed = any(session.get("status") == "missed" for session in week)
    hrv_low = str(hrv_status or "").upper() in {"LOW", "POOR", "UNBALANCED"}
    if not missed and not hrv_low:
        return None
    reason = "Et planlagt pas blev sprunget over." if missed else "HRV-status er lav eller ubalanceret."
    if len(week) != 5:
        return {"available": False, "reason": reason, "message": "Ugen skal have præcis fem planlagte løbepas."}
    if sum(bool(session.get("hard")) for session in week) > 2:
        return {"available": False, "reason": reason, "message": "Planen har allerede mere end to hårde pas."}
    if any(not session.get("eventId", session.get("event_id")) for session in week):
        return {"available": False, "reason": reason, "message": "Kalenderen mangler event-id på et af løbepassene."}
    fixed = [session for session in week if session.get("status") == "completed"]
    if any(date.fromisoformat(session["date"]).weekday() == 5 for session in fixed):
        return {"available": False, "reason": reason, "message": "Et gennemført pas ligger allerede lørdag."}
    movable = sorted(
        (session for session in week if session not in fixed),
        key=lambda session: session["date"],
    )
    fixed_dates = {session["date"] for session in fixed}
    candidates = [
        (monday + timedelta(days=offset)).isoformat()
        for offset in (0, 1, 2, 3, 4, 6)
        if (monday + timedelta(days=offset)) >= today
        and (monday + timedelta(days=offset)).isoformat() not in fixed_dates
    ]
    if len(candidates) < len(movable):
        return {"available": False, "reason": reason, "message": "Der er ikke fem mulige løbedage tilbage før søndag."}
    fixed_hard = {session["date"] for session in fixed if session.get("hard")}
    best: tuple[float, list[str]] | None = None
    for slots in combinations(candidates, len(movable)):
        if len(set(slots) | fixed_dates) != 5:
            continue
        for assignment in permutations(slots):
            dates_by_session = {
                session.get("eventId", session.get("event_id")): day
                for session, day in zip(movable, assignment, strict=True)
            }
            hard_days = list(fixed_hard) + [
                dates_by_session[session.get("eventId", session.get("event_id"))]
                for session in movable if session.get("hard")
            ]
            ordinals = sorted(date.fromisoformat(day).toordinal() for day in hard_days)
            if any(right - left <= 1 for left, right in zip(ordinals, ordinals[1:])):
                continue
            cost = sum(
                abs((date.fromisoformat(day) - date.fromisoformat(session["date"])).days)
                + (14 if session.get("status") == "missed" and day == session["date"] else 0)
                for session, day in zip(movable, assignment, strict=True)
            )
            if best is None or cost < best[0]:
                best = (cost, list(assignment))
    if best is None:
        return {"available": False, "reason": reason, "message": "Kan ikke placere fem løbedage med højst to ikke-sammenhængende kvalitetspas."}
    rescheduled = {
        session.get("eventId", session.get("event_id")): day
        for session, day in zip(movable, best[1], strict=True)
    }
    rows = [
        {
            "eventId": session.get("eventId", session.get("event_id")),
            "title": session.get("title"),
            "hard": bool(session.get("hard")),
            "oldDate": session["date"],
            "date": rescheduled.get(session.get("eventId", session.get("event_id")), session["date"]),
        }
        for session in week
    ]
    return {"available": True, "reason": reason, "sessions": rows}


def sleep_performance_analysis(
    activities: list[dict[str, Any]],
    plan_sessions: list[dict[str, Any]],
    sleep_by_date: dict[str, dict[str, Any]],
    hrv_by_date: dict[str, dict[str, Any]],
) -> dict[str, Any]:
    """Compare prior-night sleep/HRV with pace and heart rate in hard runs."""
    sessions = {row.get("date"): row for row in plan_sessions if isinstance(row, dict)}
    observations = []
    for activity in sorted(activities, key=lambda row: row.get("date") or ""):
        if activity.get("sport") != "run" or not isinstance(activity.get("date"), str):
            continue
        if num(activity.get("aerobic")) < 3.5 and num(activity.get("anaerobic")) < 2:
            continue
        try:
            previous_day = (date.fromisoformat(activity["date"]) - timedelta(days=1)).isoformat()
        except ValueError:
            continue
        sleep = sleep_by_date.get(previous_day) or {}
        hrv = hrv_by_date.get(previous_day) or {}
        if sleep.get("score") is None and hrv.get("lastNight") is None:
            continue
        session = sessions.get(activity["date"]) or {}
        target = num(session.get("target_pace_s"))
        if target <= 0:
            text = session.get("target_pace")
            match = re.search(r"(\d{1,2}):(\d{2})", text) if isinstance(text, str) else None
            target = int(match.group(1)) * 60 + int(match.group(2)) if match else 0
        pace_value = num(activity.get("pace"))
        observations.append({
            "date": activity["date"],
            "name": activity.get("name"),
            "sleepDate": previous_day,
            "sleepScore": num(sleep.get("score")) or None,
            "hrv": num(hrv.get("lastNight")) or None,
            "hrvStatus": hrv.get("status"),
            "pace": pace_value or None,
            "targetPace": target or None,
            "paceDelta": round(pace_value - target, 1) if pace_value > 0 and target > 0 else None,
            "averageHr": num(activity.get("averageHr")) or None,
        })

    def correlation(x_key: str, y_key: str) -> float | None:
        pairs = [
            (num(row.get(x_key)), num(row.get(y_key)))
            for row in observations
            if row.get(x_key) is not None and row.get(y_key) is not None
        ]
        if len(pairs) < 3:
            return None
        x_mean = sum(x for x, _ in pairs) / len(pairs)
        y_mean = sum(y for _, y in pairs) / len(pairs)
        numerator = sum((x - x_mean) * (y - y_mean) for x, y in pairs)
        denominator = math.sqrt(
            sum((x - x_mean) ** 2 for x, _ in pairs)
            * sum((y - y_mean) ** 2 for _, y in pairs)
        )
        return round(numerator / denominator, 2) if denominator else None

    return {
        "count": len(observations),
        "observations": observations,
        "sleepVsPaceDelta": correlation("sleepScore", "paceDelta"),
        "sleepVsHeartRate": correlation("sleepScore", "averageHr"),
        "hrvVsPaceDelta": correlation("hrv", "paceDelta"),
    }


def race_day_plan(today: date, race_day: date = date(2026, 12, 19)) -> dict[str, Any]:
    """Race-week taper, warm-up, pacing and fueling guidance for the 5 km goal."""
    days_left = (race_day - today).days
    splits = [212, 210, 210, 209, 207]
    return {
        "raceDate": race_day.isoformat(),
        "daysLeft": days_left,
        "available": 0 <= days_left <= 7,
        "passed": days_left < 0,
        "targetSeconds": GOAL_5K_SECONDS,
        "splits": [
            {"km": index + 1, "seconds": seconds}
            for index, seconds in enumerate(splits)
        ],
        "taper": [
            {"daysBefore": 7, "title": "En uge før", "detail": "Rolig tur 7–8 km og 4 korte strides."},
            {"daysBefore": 6, "title": "Seks dage før", "detail": "Kort, let kvalitet: 4 × 2 min omkring 5 km-fart; god pause."},
            {"daysBefore": 5, "title": "Fem dage før", "detail": "Rolig tur 6–8 km; ingen ekstra hård træning."},
            {"daysBefore": 4, "title": "Fire dage før", "detail": "20–30 min let løb og 4 × 20 sek strides."},
            {"daysBefore": 3, "title": "Tre dage før", "detail": "Hvile eller 20 min meget let, afhængigt af vaner."},
            {"daysBefore": 2, "title": "To dage før", "detail": "20–25 min let løb og 3–4 korte strides."},
            {"daysBefore": 1, "title": "Dagen før", "detail": "Hvile; spis velkendte, kulhydratrige måltider og drik normalt."},
        ],
        "warmup": [
            "15–20 min roligt løb.",
            "Dynamiske bevægelser og 3–4 korte strides.",
            "Afslut opvarmningen 3–5 min før start; hold dig varm.",
        ],
        "fueling": [
            "Dagen før: velkendte kulhydratrige måltider; undgå at eksperimentere.",
            "Løbsdag: velkendt morgenmad 2–3 timer før start og lidt vand efter tørst.",
            "Under løbet: 0 g kulhydrat og 0 ml væske pr. km – 5 km er for kort til, at det hjælper.",
        ],
    }


def training_log(daily: dict[date, dict[str, float]], today: date, weeks: int = 16) -> list[dict[str, Any]]:
    """Sixteen Monday-Sunday weeks for the training log."""
    first = week_start(today) - timedelta(weeks=weeks - 1)
    rows = []
    for index in range(weeks):
        start = first + timedelta(weeks=index)
        days = []
        for offset in range(7):
            day = start + timedelta(days=offset)
            bucket = daily.get(day, {})
            days.append(
                {
                    "date": day.isoformat(),
                    "load": round(bucket.get("load", 0), 1),
                    "distance": round(bucket.get("distance", 0), 0),
                    "moving": round(bucket.get("moving", 0), 0),
                    "count": int(bucket.get("count", 0)),
                    "future": day > today,
                }
            )
        rows.append({"start": start.isoformat(), "days": days})
    return rows


def week_progress(daily: dict[date, dict[str, float]], today: date) -> dict[str, Any]:
    """This week against the average of the previous four full weeks."""
    current = week_start(today)
    def span(start: date, days: int) -> tuple[float, float, float]:
        distance = moving = load = 0.0
        for offset in range(days):
            bucket = daily.get(start + timedelta(days=offset), {})
            distance += bucket.get("distance", 0)
            moving += bucket.get("moving", 0)
            load += bucket.get("load", 0)
        return distance, moving, load

    distance, moving, load = span(current, (today - current).days + 1)
    previous = []
    for index in range(1, 5):
        previous.append(span(current - timedelta(weeks=index), 7))
    count = len(previous) or 1
    return {
        "distance": round(distance, 0),
        "moving": round(moving, 0),
        "load": round(load, 1),
        "suggestedDistance": round(sum(item[0] for item in previous) / count, 0),
        "suggestedMoving": round(sum(item[1] for item in previous) / count, 0),
        "suggestedLoad": round(sum(item[2] for item in previous) / count, 1),
    }


def _phrase(value: Any) -> str:
    if not isinstance(value, str) or not value:
        return "Ingen status"
    head = value.split("_", 1)[0]
    return PHRASES.get(head, head.replace("_", " ").title())


def _training(payload: dict[str, Any] | None) -> dict[str, Any]:
    status = (payload or {}).get("mostRecentTrainingStatus") or {}
    latest = status.get("latestTrainingStatusData") or {}
    node = next(iter(latest.values()), {}) if isinstance(latest, dict) else {}
    if not isinstance(node, dict):
        node = {}
    acute = node.get("acuteTrainingLoadDTO") or {}
    vo2_block = (payload or {}).get("mostRecentVO2Max") or {}
    generic = vo2_block.get("generic") if isinstance(vo2_block, dict) else {}
    if not isinstance(generic, dict):
        generic = {}
    return {
        "label": _phrase(node.get("trainingStatusFeedbackPhrase")),
        "acute": acute.get("dailyTrainingLoadAcute"),
        "chronic": acute.get("dailyTrainingLoadChronic"),
        "acwr": acute.get("dailyAcuteChronicWorkloadRatio"),
        "vo2": generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue"),
        "sport": node.get("sport"),
    }


def _sleep(payload: dict[str, Any] | None) -> dict[str, Any] | None:
    dto = (payload or {}).get("dailySleepDTO") or {}
    if not dto:
        return None
    scores = dto.get("sleepScores") or {}
    overall = scores.get("overall") or {}

    def part(key: str) -> str | None:
        block = scores.get(key) or {}
        value = block.get("qualifierKey")
        return value if isinstance(value, str) else None

    return {
        "score": overall.get("value"),
        "qualifier": overall.get("qualifierKey"),
        "seconds": num(dto.get("sleepTimeSeconds")),
        "deep": num(dto.get("deepSleepSeconds")),
        "light": num(dto.get("lightSleepSeconds")),
        "rem": num(dto.get("remSleepSeconds")),
        "awake": num(dto.get("awakeSleepSeconds")),
        "awakeCount": dto.get("awakeCount"),
        "avgHr": dto.get("avgHeartRate"),
        "spo2": dto.get("averageSpO2Value"),
        "start": dto.get("sleepStartTimestampGMT"),
        "end": dto.get("sleepEndTimestampGMT"),
        "parts": {
            "duration": part("totalDuration"),
            "deep": part("deepPercentage"),
            "rem": part("remPercentage"),
            "light": part("lightPercentage"),
            "awake": part("awakeCount"),
            "stress": part("stress"),
        },
    }


def _series_from_pairs(pairs: Any, limit: int = 240) -> list[list[float | None]]:
    if not isinstance(pairs, list):
        return []
    cleaned: list[list[float | None]] = []
    for item in pairs:
        if not isinstance(item, (list, tuple)) or len(item) < 2:
            continue
        stamp = num(item[0])
        if stamp <= 0:
            continue
        value = item[1]
        cleaned.append([stamp, None if value is None else num(value)])
    if len(cleaned) <= limit:
        return cleaned
    step = len(cleaned) / limit
    return [cleaned[min(len(cleaned) - 1, int(index * step))] for index in range(limit)]


def hrv_status_label(status: Any) -> str | None:
    """Danish label for a Garmin HRV status. Unknown codes stay as Garmin sent them."""
    if not isinstance(status, str) or not status:
        return None
    return HRV_LABELS.get(status, status)


def _baseline(row: Any) -> dict[str, Any]:
    if not isinstance(row, dict):
        return {}
    baseline = row.get("baseline")
    return baseline if isinstance(baseline, dict) else {}


def shape_hrv(day_payload: Any, range_payload: Any = None) -> dict[str, Any]:
    """Turn one night plus the daily HRV range into chart rows.

    The range payload's account id is never copied. Reading times stay local
    strings, because Garmin's local millisecond stamps are shifted.
    """
    summary = {}
    if isinstance(day_payload, dict) and isinstance(day_payload.get("hrvSummary"), dict):
        summary = day_payload["hrvSummary"]
    baseline = _baseline(summary)
    history: list[dict[str, Any]] = []
    summaries = range_payload.get("hrvSummaries") if isinstance(range_payload, dict) else None
    for row in summaries or []:
        if not isinstance(row, dict):
            continue
        if row.get("lastNightAvg") is None and row.get("weeklyAvg") is None:
            continue
        row_baseline = _baseline(row)
        history.append(
            {
                "date": row.get("calendarDate"),
                "lastNight": row.get("lastNightAvg"),
                "weekly": row.get("weeklyAvg"),
                "high": row.get("lastNight5MinHigh"),
                "status": hrv_status_label(row.get("status")),
                "statusKey": row.get("status"),
                "baselineLow": row_baseline.get("balancedLow"),
                "baselineHigh": row_baseline.get("balancedUpper"),
                "lowUpper": row_baseline.get("lowUpper"),
            }
        )
    history.sort(key=lambda item: item.get("date") or "")
    readings: list[dict[str, Any]] = []
    raw_readings = day_payload.get("hrvReadings") if isinstance(day_payload, dict) else None
    for item in raw_readings or []:
        if not isinstance(item, dict) or item.get("hrvValue") is None:
            continue
        readings.append({"t": item.get("readingTimeLocal"), "v": item.get("hrvValue")})
    shaped: dict[str, Any] = {
        "lastNight": summary.get("lastNightAvg"),
        "weekly": summary.get("weeklyAvg"),
        "high": summary.get("lastNight5MinHigh"),
        "status": hrv_status_label(summary.get("status")),
        "statusKey": summary.get("status"),
        "baselineLow": baseline.get("balancedLow"),
        "baselineHigh": baseline.get("balancedUpper"),
        "lowUpper": baseline.get("lowUpper"),
        "history": history,
        "readings": readings,
    }
    match = next((row for row in history if row.get("date") == summary.get("calendarDate")), None)
    donor = match or (history[-1] if history else None)
    if donor:
        for key in ("baselineLow", "baselineHigh", "lowUpper"):
            if shaped[key] is None:
                shaped[key] = donor[key]
        if match:
            for key in ("high", "weekly", "lastNight", "status", "statusKey"):
                if shaped[key] is None:
                    shaped[key] = match[key]
    return shaped


def _device_label(device: dict[str, Any]) -> str | None:
    for key in _DEVICE_NAME_KEYS:
        value = device.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def export_history_rows(rows: Any) -> list[dict[str, Any]]:
    """Map saved HRV summary rows onto the dashboard history shape."""
    history: list[dict[str, Any]] = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if row.get("lastNightAvg") is None and row.get("weeklyAvg") is None:
            continue
        history.append(
            {
                "date": row.get("date"),
                "lastNight": row.get("lastNightAvg"),
                "weekly": row.get("weeklyAvg"),
                "high": row.get("fiveMinHigh"),
                "status": hrv_status_label(row.get("status")),
                "statusKey": row.get("status"),
                "baselineLow": row.get("baselineLow"),
                "baselineHigh": row.get("baselineHigh"),
                "lowUpper": row.get("lowUpper"),
            }
        )
    return history


def merge_hrv_history(live: Any, exported: Any) -> list[dict[str, Any]]:
    """Keep every saved night, and let a live row replace the same date."""
    merged: dict[str, dict[str, Any]] = {}
    for row in list(exported or []) + list(live or []):
        if isinstance(row, dict) and isinstance(row.get("date"), str):
            merged[row["date"]] = row
    return [merged[day] for day in sorted(merged)]


def find_epix(devices: Any) -> dict[str, Any] | None:
    """Return the Epix Pro Gen 2 name and device id, without the serial number."""
    if not isinstance(devices, list):
        return None
    matches: list[dict[str, Any]] = []
    for device in devices:
        if not isinstance(device, dict):
            continue
        blob = " ".join(
            str(device.get(key) or "")
            for key in ("applicationKey", *_DEVICE_NAME_KEYS)
        ).lower()
        if "epix" in blob and ("pro" in blob or "gen2" in blob or "gen 2" in blob):
            matches.append(device)
    if not matches:
        return None
    matches.sort(key=lambda device: (0 if "pro" in str(device.get("applicationKey") or "").lower() else 1))
    chosen = matches[0]
    return {"name": _device_label(chosen) or "Epix Pro", "id": chosen.get("deviceId")}


def _safe(warnings: list[str], name: str, fn: Any, *args: Any, default: Any = None) -> Any:
    try:
        return fn(*args)
    except Exception as exc:
        warnings.append(f"{name}: {type(exc).__name__}")
        return default


def run_year(raw_list: Any, today: date) -> dict[str, Any]:
    """Weekly running totals (Mon-based) from Jan 1 of this year to today; running types only."""
    jan1 = date(today.year, 1, 1)
    first = jan1 - timedelta(days=jan1.weekday())
    weeks: dict[str, dict[str, float]] = {}
    d = first
    while d <= today:
        weeks[d.isoformat()] = {"km": 0.0, "sec": 0.0, "up": 0.0}
        d += timedelta(days=7)
    seen: set[Any] = set()
    runs_list: list[dict[str, Any]] = []
    ytd = 0.0
    for raw in raw_list if isinstance(raw_list, list) else []:
        if not isinstance(raw, dict) or raw.get("activityId") in seen:
            continue
        kind = str(((raw.get("activityType") or {}).get("typeKey")) or "")
        if "running" not in kind:
            continue
        try:
            day = date.fromisoformat(str(raw.get("startTimeLocal") or "")[:10])
        except ValueError:
            continue
        if day < jan1 or day > today:
            continue
        seen.add(raw.get("activityId"))
        km = (num(raw.get("distance")) or 0) / 1000
        ytd += km
        sec = num(raw.get("movingDuration")) or num(raw.get("duration")) or 0
        splits = {k: round(num(raw.get("fastestSplit_" + k))) for k in ("1000", "5000", "10000", "21098", "42195") if num(raw.get("fastestSplit_" + k))}
        runs_list.append({
            "id": raw.get("activityId"), "date": day.isoformat(), "time": str(raw.get("startTimeLocal") or "")[11:16],
            "name": str(raw.get("activityName") or "Løb"), "km": round(km, 2), "sec": round(sec),
            "pace": round(sec / km) if km > 0.2 else None, "hr": round(num(raw.get("averageHR")) or 0) or None,
            "up": round(num(raw.get("elevationGain")) or 0), "type": kind,
            "race": str((raw.get("eventType") or {}).get("typeKey") or "") == "race",
            "te": str(raw.get("trainingEffectLabel") or ""), "splits": splits,
        })
        w = weeks.get((day - timedelta(days=day.weekday())).isoformat())
        if w is not None:
            w["km"] += km
            w["sec"] += num(raw.get("movingDuration")) or num(raw.get("duration")) or 0
            w["up"] += num(raw.get("elevationGain")) or 0
    return {"year": today.year, "ytdKm": round(ytd, 1), "runs": len(seen),
            "weeks": [{"from": k, "km": round(v["km"], 2), "sec": round(v["sec"]), "up": round(v["up"])} for k, v in weeks.items()],
            "list": sorted(runs_list, key=lambda r: (r["date"], r["time"]), reverse=True)}


def build_dashboard(
    client: Any,
    today: date | None = None,
    history_days: int = HISTORY_DAYS,
    overrides: dict[str, Any] | None = None,
    goals_config: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Collect one dashboard payload. Network calls stay inside this function."""
    today = today or date.today()
    start = today - timedelta(days=history_days)
    warnings: list[str] = []
    summary = _safe(warnings, "Dagsoversigt", client.get_user_summary, today.isoformat(), default={}) or {}
    resting = num(summary.get("restingHeartRate")) or 50
    raw_activities = _safe(
        warnings,
        "Aktiviteter",
        client.get_activities_by_date,
        start.isoformat(),
        today.isoformat(),
        default=[],
    )
    if not isinstance(raw_activities, list):
        raw_activities = []
    activities = []
    seen: set[Any] = set()
    for raw in raw_activities:
        if not isinstance(raw, dict):
            continue
        activity = normalize_activity(raw, resting)
        if activity is None or activity["id"] in seen:
            continue
        seen.add(activity["id"])
        activities.append(activity)
    activities.sort(key=lambda item: item["start"], reverse=True)
    similar = similar_session_comparisons(activities)
    for activity in activities:
        comparison = similar.get(activity.get("id"))
        if comparison:
            activity["similarSession"] = comparison
    weather_by_id = {
        raw["activityId"]: raw for raw in raw_activities
        if isinstance(raw, dict) and raw.get("activityId") in seen
    }
    for activity in activities[:30]:
        raw = weather_by_id.get(activity["id"], {})
        lat_raw, lon_raw = raw.get("startLatitude"), raw.get("startLongitude")
        if (activity["sport"] != "run" or isinstance(lat_raw, bool) or isinstance(lon_raw, bool)
                or not isinstance(lat_raw, (int, float)) or not isinstance(lon_raw, (int, float))
                or not math.isfinite(lat_raw) or not math.isfinite(lon_raw)):
            continue
        try:
            started = _parse_start(raw.get("startTimeLocal"))
            if started:
                activity["weather"] = historical_weather(
                    started.date().isoformat(), started.hour, float(lat_raw), float(lon_raw)
                )
        except Exception as exc:
            warnings.append(f"Vejr {activity['date']}: {type(exc).__name__}")

    sleep = _sleep(_safe(warnings, "Søvn", client.get_sleep_data, today.isoformat()))
    hrv_payload = _safe(warnings, "HRV", client.get_hrv_data, today.isoformat()) or {}
    hrv_start = (today - timedelta(days=HRV_RANGE_DAYS)).isoformat()
    hrv_range = _safe(warnings, "HRV-historik", client.get_hrv_data_range, hrv_start, today.isoformat())
    hrv = shape_hrv(hrv_payload, hrv_range)
    device = find_epix(_safe(warnings, "Enheder", client.get_devices, default=[]))
    readiness = _safe(warnings, "Readiness", client.get_morning_training_readiness, today.isoformat()) or {}
    if not isinstance(readiness, dict):
        readiness = {}
    training = _training(_safe(warnings, "Træningsstatus", client.get_training_status, today.isoformat()))
    heart = _safe(warnings, "Puls", client.get_heart_rates, today.isoformat()) or {}
    heart_pairs = heart.get("heartRateValues") if isinstance(heart, dict) else []
    battery_days = _safe(warnings, "Body Battery", client.get_body_battery, today.isoformat(), today.isoformat()) or []
    battery_pairs: list[Any] = []
    battery_meta: dict[str, Any] = {}
    if isinstance(battery_days, list) and battery_days and isinstance(battery_days[0], dict):
        battery_meta = battery_days[0]
        battery_pairs = battery_meta.get("bodyBatteryValuesArray") or []

    pr_rows = apply_record_overrides(
        compact_personal_records(_safe(warnings, "Rekorder", client.get_personal_record, default=[])), overrides or {}
    )
    prediction_start = (today - timedelta(days=PREDICTION_DAYS)).isoformat()
    prediction_raw = _safe(
        warnings, "Løbsforudsigelse", client.get_race_predictions, prediction_start, today.isoformat(), "daily"
    )
    if not prediction_rows(prediction_raw):
        prediction_raw = _safe(warnings, "Løbsforudsigelse (seneste)", client.get_race_predictions)
    goals = build_goals(goals_config or DEFAULT_GOALS, today, activities, pr_rows, prediction_raw,
                        excluded_activity_ids(overrides))
    goal = next((item for item in goals if item.get("primary")), goals[0] if goals else None)
    garmin_predictions = {
        key: rows[-1]["seconds"]
        for key, field in (("5k", "time5K"), ("10k", "time10K"), ("half", "timeHalfMarathon"), ("marathon", "timeMarathon"))
        if (rows := prediction_rows(prediction_raw, field))
    }

    daily = _daily_map(activities)
    first_day = start
    loads = []
    cursor = first_day
    while cursor <= today:
        loads.append((cursor, daily.get(cursor, {}).get("load", 0.0)))
        cursor += timedelta(days=1)
    full_series = fitness_series(loads)
    current = full_series[-1] if full_series else {"fitness": 0, "fatigue": 0, "form": 0}
    threshold = threshold_pace(activities)
    power_threshold = running_threshold_power(activities)
    for activity in activities:
        power = activity.get("normPower")
        if power and power_threshold:
            intensity = power / power_threshold
            activity["intensity"] = round(intensity, 2)
            hours = (activity.get("moving") or 0) / 3600
            activity["powerLoad"] = round(hours * intensity * intensity * 100, 0)
        else:
            activity["intensity"] = None
            activity["powerLoad"] = None

    qualifier_map = {
        "EXCELLENT": "Fremragende",
        "GOOD": "God",
        "FAIR": "Middel",
        "POOR": "Dårlig",
        "NONE": None,
    }

    def qualify(value: Any) -> str | None:
        if not isinstance(value, str):
            return None
        return qualifier_map.get(value, value.title())

    if sleep:
        sleep["qualifierLabel"] = qualify(sleep.get("qualifier"))
        sleep["parts"] = {key: qualify(value) for key, value in (sleep.get("parts") or {}).items()}

    readiness_labels = {
        "PRIME": "Optimal",
        "HIGH": "Høj",
        "MODERATE": "Moderat",
        "LOW": "Lav",
        "VERY_LOW": "Meget lav",
        "NONE": "Ingen",
    }

    return {
        "date": today.isoformat(),
        "warnings": warnings,
        "device": device,
        "today": {
            "steps": summary.get("totalSteps"),
            "stepGoal": summary.get("dailyStepGoal"),
            "calories": summary.get("totalKilocalories"),
            "activeCalories": summary.get("activeKilocalories"),
            "distance": summary.get("totalDistanceMeters"),
            "moderateMinutes": summary.get("moderateIntensityMinutes"),
            "vigorousMinutes": summary.get("vigorousIntensityMinutes"),
            "intensityGoal": summary.get("intensityMinutesGoal"),
            "floors": summary.get("floorsAscended"),
            "restingHr": summary.get("restingHeartRate"),
            "minHr": summary.get("minHeartRate"),
            "maxHr": summary.get("maxHeartRate"),
            "stress": summary.get("averageStressLevel"),
            "stressRest": summary.get("restStressDuration"),
            "stressLow": summary.get("lowStressDuration"),
            "stressMedium": summary.get("mediumStressDuration"),
            "stressHigh": summary.get("highStressDuration"),
            "spo2": summary.get("averageSpo2"),
            "respiration": summary.get("avgWakingRespirationValue"),
            "bodyBattery": summary.get("bodyBatteryMostRecentValue"),
            "bodyBatteryHigh": summary.get("bodyBatteryHighestValue"),
            "bodyBatteryLow": summary.get("bodyBatteryLowestValue"),
            "bodyBatteryCharged": summary.get("bodyBatteryChargedValue"),
            "bodyBatteryDrained": summary.get("bodyBatteryDrainedValue"),
            "bodyBatterySeries": _series_from_pairs(battery_pairs, limit=96),
            "heartRate": _series_from_pairs(heart_pairs, limit=240),
            "sleep": sleep,
            "hrv": hrv,
            "readiness": {
                "score": readiness.get("score"),
                "level": readiness_labels.get(readiness.get("level"), readiness.get("level")),
                "recoveryMinutes": readiness.get("recoveryTime"),
            },
            "training": training,
            "recommendation": daily_recommendation(
                {"score": readiness.get("score"), "level": readiness_labels.get(readiness.get("level"), readiness.get("level"))},
                hrv,
                summary.get("bodyBatteryHighestValue") or summary.get("bodyBatteryMostRecentValue"),
                sleep.get("score") if isinstance(sleep, dict) else None,
            ),
        },
        "goal": goal,
        "goals": goals,
        "garminPredictions": garmin_predictions,
        "raceReadiness": race_readiness(today, activities),
        "paceZones": goal_pace_zones(),
        "activities": activities,
        "fitness": {
            "series": chart_rows(full_series),
            "current": {
                "fitness": current["fitness"],
                "fatigue": current["fatigue"],
                "form": current["form"],
                "label": form_label(current["form"]),
            },
        },
        "runYear": run_year(_safe(warnings, "Løbeår", client.get_activities_by_date, date(today.year, 1, 1).isoformat(), today.isoformat(), default=[]), today),
        "log": training_log(daily, today),
        "week": week_progress(daily, today),
        "weeklyReport": weekly_report(activities, today),
        "injuryRisk": injury_risk(activities, today),
        "racePlan": race_day_plan(today),
        "zones": {
            "hr": _sum_zones(activities, "hrZones", HR_ZONE_NAMES),
            "power": _sum_zones(activities, "powerZones", POWER_ZONE_NAMES),
            "pace": pace_zones(activities, threshold),
            "powerThreshold": power_threshold,
        },
        "efforts": best_efforts(activities, today),
        "matched": matched_activities(activities),
    }


# --- Goal, plan and daily recommendation ----------------------------------

# TILPAS: maal og loebsdatoer via miljoevariabler (se README).
GOAL_5K_SECONDS = int(os.getenv("GOAL_5K_SECONDS", str(20 * 60)))
GOAL_DATE = os.getenv("GOAL_DATE", "2099-01-01")
RACE_COUNTDOWNS = tuple(json.loads(os.getenv("RACE_COUNTDOWNS_JSON", "[]")) or [
    {"date": GOAL_DATE, "label": "Loeb"},
    # Example later race: {"date": "YYYY-MM-DD", "label": "Marathon", "goal": "sub X:XX", "later": True}
])
PR_5K_TYPE_ID = 3
EASY_HR_LIMIT = int(os.getenv("EASY_HR_LIMIT", "145"))
PREDICTION_DAYS = 180
FAST_EFFORT_FACTOR = 1.15
RIEGEL_EXPONENT = 1.06
PREDICTION_LOOKBACK_DAYS = 42
PACE_ZONE_MULTIPLIERS = {
    "interval": (0.97, 1.0),
    "threshold": (1.05, 1.10),
    "easy": (1.25, 1.45),
    "long": (1.30, 1.55),
}
MILESTONE_TYPES = {"Test", "Løb"}
TRAINING_MARKERS = ("🏃", "💪", "🚴", "🏊", "🛌", "#training", "[dp-plan]")
_TRAINING_WORDS = re.compile(
    r"\b(rolig|interval\w*|tærskel|tempo|langtur|test|tidsprøve|løb|løbetur|styrke|stigningsløb|strides|"
    r"restitution|bakke\w*|fartleg|easy|threshold|long run|race)\b"
    r"|\d+(?:[.,]\d+)?\s*(?:-\s*\d+(?:[.,]\d+)?\s*)?km\b"
    r"|\b\d+\s*[x×]\s*\d+",
    re.IGNORECASE,
)


def is_training_title(title: str | None, description: str | None = None) -> bool:
    """True only for training sessions: an emoji/marker our sync sets, or a training keyword in the title.
    Anything else on the calendar (meetings, interviews, birthdays) is not training."""
    text = str(title or "").strip()
    if not text:
        return False
    if any(marker in text for marker in TRAINING_MARKERS) or "[dp-plan]" in str(description or ""):
        return True
    return bool(_TRAINING_WORDS.search(text))
QUALITY_TYPES = {"Intervaller", "Tærskel"}
MAX_MILESTONES = 6


def plan_milestones(sessions: list[dict[str, Any]], today: date, limit: int = MAX_MILESTONES) -> list[dict[str, Any]]:
    """Key sessions only: upcoming tests/races plus the biggest quality sessions (by work_km), max `limit`, by date."""
    iso = today.isoformat()
    upcoming = [row for row in sessions if isinstance(row.get("date"), str) and row["date"] >= iso]
    keys = [row for row in upcoming if row.get("type") in MILESTONE_TYPES]
    quality = [row for row in upcoming if row.get("type") in QUALITY_TYPES and row.get("hard")]
    quality.sort(key=lambda row: (-float(row.get("work_km") or row.get("est_distance_km") or 0), row["date"]))
    chosen = keys[:limit] + quality[:max(0, limit - len(keys))]
    return [
        {"date": row["date"], "type": row.get("type"), "title": row.get("title"),
         "daysLeft": (date.fromisoformat(row["date"]) - today).days}
        for row in sorted(chosen, key=lambda row: row["date"])
    ]
RUN_PLAN_TYPES = {"Intervaller", "Tærskel", "Rolig", "Langtur", "Test", "Løb"}


def _shifted_ms_date(value: Any) -> str | None:
    """Garmin's '...Local' millisecond stamps are local wall time encoded as UTC."""
    stamp = num(value)
    if stamp <= 0:
        return None
    return datetime.fromtimestamp(stamp / 1000, tz=timezone.utc).date().isoformat()


def personal_record_5k(records: Any) -> dict[str, Any] | None:
    """The 5 km personal record from Garmin's PR list, without activity ids."""
    if not isinstance(records, list):
        return None
    for record in records:
        if not isinstance(record, dict) or record.get("typeId") != PR_5K_TYPE_ID:
            continue
        seconds = num(record.get("value"))
        if seconds <= 0:
            return None
        day = _shifted_ms_date(record.get("activityStartDateTimeLocal"))
        if day is None and isinstance(record.get("prStartTimeGmtFormatted"), str):
            day = record["prStartTimeGmtFormatted"][:10]
        return {"seconds": round(seconds, 1), "date": day, "source": "Garmin PR"}
    return None


def prediction_rows(payload: Any, field: str = "time5K") -> list[dict[str, Any]]:
    """Daily race-predictor rows for one distance (time5K, time10K, ...) as {date, seconds}."""
    rows = payload if isinstance(payload, list) else [payload] if isinstance(payload, dict) else []
    out: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        seconds = num(row.get(field))
        day = row.get("calendarDate")
        if seconds > 0 and isinstance(day, str):
            out[day] = seconds
    return [{"date": day, "seconds": out[day]} for day in sorted(out)]


def _gap(seconds: float | None, goal: float, meters: float = 5000) -> dict[str, Any] | None:
    if not seconds:
        return None
    km = meters / 1000
    return {
        "seconds": round(seconds, 1),
        "pace": round(seconds / km, 1),
        "gap": round(seconds - goal, 1),
        "gapPace": round((seconds - goal) / km, 1),
    }


def goal_progress(
    today: date,
    activities: list[dict[str, Any]],
    pr: dict[str, Any] | None = None,
    predictions: list[dict[str, Any]] | None = None,
    goal_seconds: float = GOAL_5K_SECONDS,
    goal_date: str | None = GOAL_DATE,
    meters: float = 5000,
    split_label: str | None = "5 km",
    excluded: set[int] | None = None,
) -> dict[str, Any]:
    """Distance to a time goal from the PR, recent splits and (if any) Garmin's predictor."""
    days_left = (date.fromisoformat(goal_date) - today).days if goal_date else None
    excluded = excluded or set()
    efforts = []
    for activity in activities:
        if activity.get("id") in excluded or not split_label:
            continue
        split = next((item for item in activity.get("splits") or [] if item.get("label") == split_label), None)
        if split and num(split.get("seconds")) > 0:
            efforts.append({"date": activity["date"], "seconds": split["seconds"], "name": activity.get("name")})
    efforts.sort(key=lambda item: item["date"])
    best_split = min(efforts, key=lambda item: item["seconds"]) if efforts else None
    best = dict(pr) if pr else None  # Garmin's official PR (or a manual correction) is the source of truth.
    if best is None and best_split:
        best = {"seconds": best_split["seconds"], "date": best_split["date"], "source": "Beregnet"}
    recent_from = (today - timedelta(days=56)).isoformat()
    recent = [item for item in efforts if item["date"] >= recent_from]
    recent_best = min(recent, key=lambda item: item["seconds"]) if recent else None
    predictions = predictions or []
    latest = predictions[-1] if predictions else None

    by_date: dict[str, dict[str, Any]] = {}
    for row in predictions:
        by_date.setdefault(row["date"], {"date": row["date"]})["predicted"] = row["seconds"]
    running_best: float | None = None
    for item in efforts:
        if item["seconds"] > goal_seconds * FAST_EFFORT_FACTOR:
            continue
        slot = by_date.setdefault(item["date"], {"date": item["date"]})
        slot["effort"] = min(item["seconds"], slot.get("effort") or item["seconds"])
    best_by_day: dict[str, float] = {}
    for item in efforts:
        if item["seconds"] > goal_seconds * FAST_EFFORT_FACTOR:
            continue
        best_by_day[item["date"]] = min(item["seconds"], best_by_day.get(item["date"], item["seconds"]))
    pr_date = pr.get("date") if pr else None
    pr_seconds = pr.get("seconds") if pr else None
    for day in best_by_day:
        by_date.setdefault(day, {"date": day})
    series = []
    for day in sorted(by_date):
        row = by_date[day]
        candidates = [value for value in (running_best, best_by_day.get(day)) if value]
        if pr_seconds and pr_date and pr_date <= day:
            candidates.append(pr_seconds)
        running_best = min(candidates) if candidates else None
        series.append(
            {
                "date": day,
                "predicted": row.get("predicted"),
                "effort": row.get("effort"),
                "best": running_best,
                "goal": goal_seconds,
            }
        )
    return {
        "goalSeconds": goal_seconds,
        "goalPace": round(goal_seconds / (meters / 1000), 1),
        "goalDate": goal_date,
        "meters": meters,
        "daysLeft": days_left,
        "weeksLeft": round(days_left / 7, 1) if days_left is not None else None,
        "best": {**_gap(best["seconds"], goal_seconds, meters), "date": best.get("date"), "source": best.get("source"),
                 "note": best.get("note"), "garminDisplay": best.get("garminDisplay")}
        if best
        else None,
        "recent": {**_gap(recent_best["seconds"], goal_seconds, meters), "date": recent_best["date"], "name": recent_best["name"]}
        if recent_best
        else None,
        "predicted": {**_gap(latest["seconds"], goal_seconds, meters), "date": latest["date"]} if latest else None,
        "series": series,
    }


def race_readiness(today: date, activities: list[dict[str, Any]],
                   goal_seconds: float = GOAL_5K_SECONDS) -> dict[str, Any]:
    """Countdown to the two target dates and project recent best run splits to 5 km."""
    first_day = (today - timedelta(days=PREDICTION_LOOKBACK_DAYS)).isoformat()
    best_by_distance: dict[int, dict[str, Any]] = {}
    for activity in activities:
        if activity.get("sport") != "run" or not isinstance(activity.get("date"), str):
            continue
        if not first_day <= activity["date"] <= today.isoformat():
            continue
        for split in activity.get("splits") or []:
            meters = split.get("meters")
            seconds = num(split.get("seconds"))
            if meters not in {1000, 1609, 5000, 10000} or seconds <= 0:
                continue
            previous = best_by_distance.get(meters)
            if previous is None or seconds < previous["seconds"]:
                best_by_distance[meters] = {
                    "date": activity["date"],
                    "meters": meters,
                    "seconds": seconds,
                }

    efforts = [
        {
            **row,
            "predicted": row["seconds"] * (5000 / row["meters"]) ** RIEGEL_EXPONENT,
        }
        for row in best_by_distance.values()
    ]
    prediction = None
    if efforts:
        estimates = sorted(row["predicted"] for row in efforts)
        middle = len(estimates) // 2
        seconds = estimates[middle] if len(estimates) % 2 else (estimates[middle - 1] + estimates[middle]) / 2
        prediction = {
            "seconds": round(seconds, 1),
            "onTrack": seconds <= goal_seconds,
            "efforts": len(efforts),
            "latestDate": max(row["date"] for row in efforts),
            "distances": sorted(row["meters"] for row in efforts),
        }
    return {
        "goalSeconds": goal_seconds,
        "events": [
            {
                **event,
                "daysLeft": (date.fromisoformat(event["date"]) - today).days,
            }
            for event in RACE_COUNTDOWNS
        ],
        "prediction": prediction,
    }


def goal_pace_zones(goal_seconds: float = GOAL_5K_SECONDS) -> dict[str, Any]:
    """Training pace ranges derived from the target 5 km pace, in seconds per km."""
    goal_pace = goal_seconds / 5
    return {
        "goalPace": round(goal_pace, 1),
        "zones": {
            name: {
                "min": round(goal_pace * multipliers[0], 1),
                "max": round(goal_pace * multipliers[1], 1),
            }
            for name, multipliers in PACE_ZONE_MULTIPLIERS.items()
        },
    }


def fueling_hint(session: dict[str, Any] | None, weight_kg: float | None) -> dict[str, Any]:
    """Simple fueling guidance for today's planned training load."""
    hard = bool(session and session.get("hard"))
    weight = num(weight_kg)
    return {
        "session": session.get("title") if session else "Hvile eller ingen planlagt træning",
        "hard": hard,
        "calorieAdjustment": 0 if hard else -350,
        "calories": (
            "Spis omkring vedligehold; undgå kalorieunderskud omkring det hårde pas."
            if hard else "Sigt efter ca. 300–400 kcal under vedligehold, hvis restitution og energi er gode."
        ),
        "carbohydrates": (
            "Prioritér kulhydrat før og efter passet; undgå at begrænse kulhydrat på hårde dage."
            if hard else "Spis almindeligt efter appetit og dagens samlede træning."
        ),
        "proteinGrams": round(weight * 1.8) if weight > 0 else None,
        "protein": (
            f"Ca. {round(weight * 1.8)} g protein (1,8 g/kg)."
            if weight > 0 else "Proteinmål: ca. 1,8 g/kg kropsvægt."
        ),
    }


def _run_summary(runs: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not runs:
        return None
    distance = sum(num(run.get("distance")) for run in runs)
    moving = sum(num(run.get("moving")) for run in runs)
    weighted = [(num(run.get("averageHr")), num(run.get("moving"))) for run in runs if run.get("averageHr")]
    weight = sum(seconds for _hr, seconds in weighted)
    avg_hr = sum(hr * seconds for hr, seconds in weighted) / weight if weight else None
    return {
        "distance": round(distance, 0),
        "moving": round(moving, 0),
        "pace": round(moving / (distance / 1000), 1) if distance > 0 and moving > 0 else None,
        "averageHr": round(avg_hr, 0) if avg_hr else None,
        "count": len(runs),
    }


def session_status(session: dict[str, Any], runs: list[dict[str, Any]], others: list[dict[str, Any]], today: date) -> str:
    """planned, today, completed, missed, too_hard, rest or optional."""
    day = date.fromisoformat(session["date"])
    kind = session.get("type")
    summary = _run_summary(runs)
    if kind not in RUN_PLAN_TYPES:
        if others or runs:
            return "completed"
        return "planned" if day >= today else "optional"
    if summary is None:
        if day > today:
            return "planned"
        return "today" if day == today else "missed"
    if kind == "Rolig" and summary["averageHr"] and summary["averageHr"] > EASY_HR_LIMIT:
        return "too_hard"
    return "completed"


def plan_view(plan: Any, activities: list[dict[str, Any]], today: date) -> dict[str, Any]:
    """This week's and next week's sessions matched against logged activities."""
    if not isinstance(plan, list):
        return {"available": False, "weeks": []}
    sessions = [
        row
        for row in plan
        if isinstance(row, dict) and isinstance(row.get("date"), str) and len(row["date"]) == 10
    ]
    by_day: dict[str, list[dict[str, Any]]] = {}
    for activity in activities:
        by_day.setdefault(activity["date"], []).append(activity)
    monday = week_start(today)
    weeks = []
    for offset, label in ((0, "Denne uge"), (1, "Næste uge")):
        start = monday + timedelta(weeks=offset)
        end = start + timedelta(days=7)
        rows = []
        planned_days = set()
        for session in sorted(sessions, key=lambda row: row["date"]):
            try:
                day = date.fromisoformat(session["date"])
            except ValueError:
                continue
            if not start <= day < end:
                continue
            planned_days.add(session["date"])
            same_day = by_day.get(session["date"], [])
            runs = [item for item in same_day if item.get("sport") == "run"]
            others = [item for item in same_day if item.get("sport") != "run"]
            rows.append(
                {
                    "date": session["date"],
                    "week": session.get("week"),
                    "type": session.get("type"),
                    "title": session.get("title"),
                    "hard": bool(session.get("hard")),
                    "status": session_status(session, runs, others, today),
                    "runs": _run_summary(runs),
                    "activities": [
                        {"name": item.get("name"), "sport": item.get("sportLabel"), "distance": item.get("distance"),
                         "pace": item.get("pace"), "averageHr": item.get("averageHr")}
                        for item in same_day
                    ],
                }
            )
        for day_iso, items in by_day.items():
            day = date.fromisoformat(day_iso)
            runs = [item for item in items if item.get("sport") == "run"]
            if start <= day < end and day_iso not in planned_days and runs:
                rows.append(
                    {
                        "date": day_iso, "week": None, "type": "Ekstra", "title": "Løb uden for planen",
                        "hard": False, "status": "extra", "runs": _run_summary(runs),
                        "activities": [
                            {"name": item.get("name"), "sport": item.get("sportLabel"), "distance": item.get("distance"),
                             "pace": item.get("pace"), "averageHr": item.get("averageHr")}
                            for item in runs
                        ],
                    }
                )
        rows.sort(key=lambda row: row["date"])
        weeks.append({"label": label, "start": start.isoformat(), "sessions": rows})
    full = full_plan(sessions, by_day, today)
    upcoming = [row for row in sorted(sessions, key=lambda row: row["date"]) if row["date"] >= today.isoformat()]
    next_hard = next((row for row in upcoming if row.get("hard")), None)
    milestones = plan_milestones(sessions, today)
    return {
        "available": True,
        "milestones": milestones,
        "count": len(sessions),
        "first": sessions and min(row["date"] for row in sessions) or None,
        "last": sessions and max(row["date"] for row in sessions) or None,
        "nextHard": {"date": next_hard["date"], "title": next_hard.get("title")} if next_hard else None,
        "weeks": weeks,
        **full,
    }


PLAN_DETAIL_FIELDS = (
    "description", "warmup", "main", "cooldown", "target_pace", "target_pace_s", "target_hr", "target_hr_range",
    "est_distance_km", "est_duration_min", "work_km", "target_seconds", "assess", "purpose", "prep_tips",
)


def current_plan_week(sessions: list[dict[str, Any]], today: date) -> int | None:
    """The plan week containing today; week 1 before the plan starts, the last week after it ends."""
    weeks = sorted({row["week"] for row in sessions if isinstance(row.get("week"), int)})
    if not weeks:
        return None
    first = min(sessions, key=lambda row: row["date"])
    last = max(sessions, key=lambda row: row["date"])
    iso = today.isoformat()
    if iso < first["date"]:
        return weeks[0]
    monday = week_start(today)
    sunday = monday + timedelta(days=6)
    in_week = [row["week"] for row in sessions if monday.isoformat() <= row["date"] <= sunday.isoformat() and isinstance(row.get("week"), int)]
    if in_week:
        return min(in_week)
    if iso > last["date"]:
        return weeks[-1]
    later = [row["week"] for row in sessions if row["date"] >= iso and isinstance(row.get("week"), int)]
    return min(later) if later else weeks[-1]


def next_session(rows: list[dict[str, Any]], today: date) -> dict[str, Any] | None:
    """Next run session to do: today's if not yet logged, else the first later one. Rest/strength days are skipped."""
    iso = today.isoformat()
    for row in sorted(rows, key=lambda item: item["date"]):
        if row.get("type") not in RUN_PLAN_TYPES or row["date"] < iso:
            continue
        if row["date"] == iso and row.get("status") in {"completed", "too_hard"}:
            continue
        return row
    return None


def full_plan(sessions: list[dict[str, Any]], by_day: dict[str, list[dict[str, Any]]], today: date) -> dict[str, Any]:
    """Every session with its workout details and matched runs, grouped by plan week."""
    rows = []
    for session in sorted(sessions, key=lambda row: row["date"]):
        try:
            date.fromisoformat(session["date"])
        except ValueError:
            continue
        same_day = by_day.get(session["date"], [])
        runs = [item for item in same_day if item.get("sport") == "run"]
        others = [item for item in same_day if item.get("sport") != "run"]
        row = {
            "date": session["date"], "week": session.get("week"), "type": session.get("type"),
            "title": session.get("title"), "hard": bool(session.get("hard")),
            "eventId": session.get("event_id", session.get("eventId")),
            "status": session_status(session, runs, others, today),
            "runs": _run_summary(runs),
            "runIds": [item.get("id") for item in runs if item.get("id") is not None],
            "otherActivities": [{"name": item.get("name"), "sport": item.get("sportLabel")} for item in others],
        }
        row.update({key: session[key] for key in PLAN_DETAIL_FIELDS if key in session})
        rows.append(row)
    weeks: dict[int, dict[str, Any]] = {}
    for row in rows:
        if not isinstance(row["week"], int):
            continue
        week = weeks.setdefault(row["week"], {"week": row["week"], "start": row["date"], "end": row["date"], "dates": [],
                                              "km": 0.0, "hard": 0})
        week["start"], week["end"] = min(week["start"], row["date"]), max(week["end"], row["date"])
        week["dates"].append(row["date"])
        week["km"] = round(week["km"] + float(row.get("est_distance_km") or 0), 1)
        week["hard"] += 1 if row["hard"] else 0
    for week in weeks.values():
        monday = week_start(date.fromisoformat(week["start"]))
        week["start"], week["end"] = monday.isoformat(), (monday + timedelta(days=6)).isoformat()
    upcoming = next_session(rows, today)
    return {
        "sessions": rows,
        "planWeeks": [weeks[key] for key in sorted(weeks)],
        "currentWeek": current_plan_week(rows, today),
        "next": upcoming["date"] if upcoming else None,
    }


def daily_recommendation(
    readiness: dict[str, Any] | None,
    hrv: dict[str, Any] | None,
    body_battery: float | None,
    sleep_score: float | None = None,
) -> dict[str, Any] | None:
    """Traffic-light advice from readiness, HRV, sleep quality and Body Battery."""
    points = 0
    worst = 0
    reasons: list[dict[str, Any]] = []
    used = 0
    score = (readiness or {}).get("score")
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        used += 1
        value = 0 if score >= 60 else 1 if score >= 40 else 2 if score >= 25 else 3
        reasons.append({"factor": "Readiness", "value": score, "level": value,
                        "text": f"Readiness {round(score)}" + (f" ({readiness.get('level')})" if readiness.get("level") else "")})
        points += value
        worst = max(worst, value)
    hrv = hrv or {}
    night = hrv.get("lastNight")
    if isinstance(night, (int, float)) and not isinstance(night, bool):
        used += 1
        low = hrv.get("baselineLow")
        high = hrv.get("baselineHigh")
        low_upper = hrv.get("lowUpper")
        status = hrv.get("statusKey")
        if status in {"LOW", "POOR"} or (isinstance(low_upper, (int, float)) and night < low_upper):
            value = 2
        elif status == "UNBALANCED" or (isinstance(low, (int, float)) and night < low):
            value = 1
        else:
            value = 0
        band = f" · baseline {round(low)}–{round(high)}" if isinstance(low, (int, float)) and isinstance(high, (int, float)) else ""
        reasons.append({"factor": "HRV", "value": night, "level": value,
                        "text": f"HRV {round(night)} ms{band}" + (f" ({hrv.get('status')})" if hrv.get("status") else "")})
        points += value
        worst = max(worst, value)
    if isinstance(body_battery, (int, float)) and not isinstance(body_battery, bool):
        used += 1
        value = 0 if body_battery >= 60 else 1 if body_battery >= 35 else 2
        reasons.append({"factor": "Body Battery", "value": body_battery, "level": value,
                        "text": f"Body Battery {round(body_battery)} (dagens top)"})
        points += value
        worst = max(worst, value)
    if isinstance(sleep_score, (int, float)) and not isinstance(sleep_score, bool):
        used += 1
        value = 0 if sleep_score >= 80 else 1 if sleep_score >= 60 else 2 if sleep_score >= 40 else 3
        reasons.append({"factor": "Søvn", "value": sleep_score, "level": value,
                        "text": f"Søvnscore {round(sleep_score)}"})
        points += value
        worst = max(worst, value)
    if not used:
        return None
    if worst >= 3 or points >= 4:
        level, advice = "red", "Byt dagens hårde pas med en rolig tur under 145 i puls eller hvile."
    elif points >= 2:
        level, advice = "amber", "Hårdt pas kun hvis det føles godt i opvarmningen; ellers rolig tur."
    else:
        level, advice = "green", "Kroppen er klar. Kør dagens kvalitetspas som planlagt."
    return {"level": level, "title": "Klar til i dag?", "advice": advice, "points": points, "reasons": reasons}


# --- All-time records -----------------------------------------------------

RIDE_TYPES = {"cycling", "road_biking", "virtual_ride", "indoor_cycling", "gravel_cycling", "mountain_biking"}
RUN_TYPES = {"running", "trail_running", "treadmill_running", "track_running"}
POOL_TYPES = {"lap_swimming"}
OPEN_WATER_TYPES = {"open_water_swimming"}
OPEN_WATER_DISTANCES = ((750, "750 m"), (1500, "1500 m"), (1900, "1900 m"), (3800, "3800 m"))
OPEN_WATER_TOLERANCE = 0.95
RUN_ORDER = ("1k", "1mi", "5k", "10k", "half", "marathon", "longest")
RIDE_ORDER = ("longest", "elevation", "40k", "power20", "power60")
POOL_ORDER = ("100m", "100yd", "400m", "500yd", "750m", "1000m", "1000yd", "1500m", "1650yd", "longest")
RUN_SPLIT_FIELDS = {"1k": "fastestSplit_1000", "1mi": "fastestSplit_1609", "5k": "fastestSplit_5000", "10k": "fastestSplit_10000"}
RUN_LABELS = {"1k": "1 km", "1mi": "1 mile", "5k": "5 km", "10k": "10 km", "half": "Halvmaraton", "marathon": "Maraton", "longest": "Længste løb"}
RIDE_LABELS = {"longest": "Længste tur", "elevation": "Mest højdemeter", "40k": "Hurtigste 40 km", "power20": "Bedste 20 min effekt", "power60": "Bedste 1 t effekt"}


def record_activity_row(raw: Any) -> dict[str, Any] | None:
    """Fields the records view needs from an activity-list entry or an activity detail."""
    if not isinstance(raw, dict):
        return None
    summary = raw.get("summaryDTO") if isinstance(raw.get("summaryDTO"), dict) else raw
    type_block = raw.get("activityType") or raw.get("activityTypeDTO") or {}
    activity_id = raw.get("activityId")
    if not isinstance(activity_id, int):
        return None
    start = summary.get("startTimeLocal") or raw.get("startTimeLocal")
    return {
        "id": activity_id,
        "name": raw.get("activityName"),
        "type": type_block.get("typeKey") if isinstance(type_block, dict) else None,
        "date": start[:10] if isinstance(start, str) else None,
        "distance": num(summary.get("distance")),
        "duration": num(summary.get("duration")),
        "moving": num(summary.get("movingDuration")),
        "elevation": num(summary.get("elevationGain")),
        "power20": num(raw.get("maxAvgPower_1200")),
        "power60": num(raw.get("maxAvgPower_3600")),
        "splits": {key: num(raw.get(field)) for key, field in RUN_SPLIT_FIELDS.items()},
    }


def _rate(sport: str, meters: float, seconds: float) -> dict[str, Any] | None:
    return record_rate(sport, "time", meters, seconds)


def _card(label: str, display: str, row: dict[str, Any] | None, source: str, rate: Any = None,
          note: str | None = None, sub: str | None = None, key: str | None = None) -> dict[str, Any]:
    activity_id = row.get("id") if row else None
    return {
        "key": key,
        "label": label,
        "display": display,
        "rate": rate,
        "date": row.get("date") if row else None,
        "activityId": activity_id,
        "activityName": row.get("name") if row else None,
        "url": activity_url(activity_id),
        "source": source,
        "note": note,
        "sub": sub,
    }


def _from_pr(pr: dict[str, Any], index: dict[int, dict[str, Any]]) -> dict[str, Any]:
    row = index.get(pr.get("activityId")) or {}
    merged = {"id": pr.get("activityId"), "name": pr.get("activityName") or row.get("name"), "date": pr.get("date") or row.get("date")}
    rate = pr.get("rate")
    sub = None
    seconds = row.get("moving") or row.get("duration")
    if pr["kind"] == "distance" and seconds:
        rate = _rate(pr["sport"], pr["value"], seconds)
        sub = "Tid " + _clock(seconds)
    elif pr["kind"] in {"elevation", "power"} and row.get("distance"):
        sub = f"Tur på {row['distance'] / 1000:.0f} km".replace(".", ",")
    card = _card(pr["label"], pr["display"], merged, "override" if pr.get("overridden") else "garmin", rate,
                 note=pr.get("note"), sub=sub, key=pr["key"])
    if pr.get("overridden"):
        card["garminDisplay"] = pr.get("garminDisplay")
        card["garminDate"] = pr.get("garminDate")
    return card


def _clock(seconds: float) -> str:
    return clock(seconds) or "–"


def _best(rows: list[dict[str, Any]], value) -> tuple[dict[str, Any], float] | None:
    scored = [(row, value(row)) for row in rows]
    scored = [(row, score) for row, score in scored if score and score > 0]
    return max(scored, key=lambda item: item[1]) if scored else None


def _fastest(rows: list[dict[str, Any]], value) -> tuple[dict[str, Any], float] | None:
    scored = [(row, value(row)) for row in rows]
    scored = [(row, score) for row, score in scored if score and score > 0]
    return min(scored, key=lambda item: item[1]) if scored else None


def open_water_estimate(rows: list[dict[str, Any]], meters: float) -> tuple[dict[str, Any], float] | None:
    """Fastest estimated time for a distance from whole-swim average pace (swims ≥ 95 % of it)."""
    def estimate(row: dict[str, Any]) -> float | None:
        distance = row.get("distance") or 0
        seconds = row.get("moving") or row.get("duration") or 0
        if distance < meters * OPEN_WATER_TOLERANCE or seconds <= 0:
            return None
        return seconds * meters / distance

    return _fastest(rows, estimate)


def records_view(
    prs: list[dict[str, Any]], activities: list[dict[str, Any]], excluded: set[int] | None = None
) -> dict[str, Any]:
    """All-time records per sport: Garmin's PRs (or corrections) first, computed values marked 'beregnet'."""
    excluded = excluded or set()
    index = {row["id"]: row for row in activities if row}
    activities = [row for row in activities if row and row["id"] not in excluded]
    by_key = {(pr["sport"], pr["key"]): pr for pr in prs}
    runs = [row for row in activities if row and row.get("type") in RUN_TYPES]
    rides = [row for row in activities if row and row.get("type") in RIDE_TYPES]
    pool = [row for row in activities if row and row.get("type") in POOL_TYPES]
    open_water = [row for row in activities if row and row.get("type") in OPEN_WATER_TYPES]
    missing: list[str] = []

    run_cards = []
    for key in RUN_ORDER:
        pr = by_key.get(("run", key))
        if pr:
            run_cards.append(_from_pr(pr, index))
            continue
        missing.append("Løb " + RUN_LABELS[key])
        if key == "longest":
            hit = _best(runs, lambda row: row["distance"])
            if hit:
                row, meters = hit
                run_cards.append(_card(RUN_LABELS[key], f"{meters / 1000:.2f} km", row, "beregnet",
                                       _rate("run", meters, row["moving"] or row["duration"]), key=key))
        elif key in RUN_SPLIT_FIELDS:
            hit = _fastest(runs, lambda row, k=key: row["splits"].get(k))
            if hit:
                row, seconds = hit
                meters = {"1k": 1000, "1mi": 1609.344, "5k": 5000, "10k": 10000}[key]
                run_cards.append(_card(RUN_LABELS[key], _clock(seconds), row, "beregnet", _rate("run", meters, seconds),
                                       note="Hurtigste split i en aktivitet", key=key))

    ride_cards = []
    for key in RIDE_ORDER:
        pr = by_key.get(("ride", key))
        if pr:
            ride_cards.append(_from_pr(pr, index))
            continue
        missing.append("Cykling " + RIDE_LABELS[key])
        hit = None
        if key == "longest":
            hit = _best(rides, lambda row: row["distance"])
            if hit:
                row, meters = hit
                ride_cards.append(_card(RIDE_LABELS[key], f"{meters / 1000:.2f} km", row, "beregnet",
                                        _rate("ride", meters, row["moving"] or row["duration"]), key=key))
        elif key == "elevation":
            hit = _best(rides, lambda row: row["elevation"])
            if hit:
                ride_cards.append(_card(RIDE_LABELS[key], f"{round(hit[1])} m", hit[0], "beregnet", key=key))
        elif key in {"power20", "power60"}:
            hit = _best(rides, lambda row, k=key: row[k])
            if hit:
                ride_cards.append(_card(RIDE_LABELS[key], f"{round(hit[1])} W", hit[0], "beregnet",
                                        note="Fra aktivitetens effektkurve", key=key))

    pool_cards = []
    for key in POOL_ORDER:
        pr = by_key.get(("swim", key))
        if pr:
            pool_cards.append(_from_pr(pr, index))
        elif key == "longest":
            missing.append("Bassin længste svømmetur")
            hit = _best(pool, lambda row: row["distance"])
            if hit:
                row, meters = hit
                pool_cards.append(_card("Længste svømmetur", f"{meters / 1000:.2f} km", row, "beregnet",
                                        _rate("swim", meters, row["moving"] or row["duration"]), key=key))
        elif key in {"100m", "400m", "750m", "1000m", "1500m"}:
            missing.append("Bassin " + key)

    open_cards = []
    for meters, label in OPEN_WATER_DISTANCES:
        hit = open_water_estimate(open_water, meters)
        if hit:
            row, seconds = hit
            open_cards.append(_card(label, _clock(seconds), row, "beregnet", _rate("swim", meters, seconds),
                                    note=f"Snittempo fra en tur på {row['distance']:.0f} m", key=f"ow{meters}"))
    hit = _best(open_water, lambda row: row["distance"])
    if hit:
        row, meters = hit
        open_cards.append(_card("Længste svømmetur", f"{meters / 1000:.2f} km", row, "beregnet",
                                _rate("swim", meters, row["moving"] or row["duration"]), key="owlongest"))
    missing.append("Åbent vand (Garmin har ingen PR-typer)")
    return {
        "run": run_cards,
        "ride": ride_cards,
        "swim": {"pool": pool_cards, "open": open_cards},
        "missing": sorted(set(missing)),
        "activityCount": len(index),
        "openWaterCount": len(open_water),
    }



# --- Goals ------------------------------------------------------------------

GOAL_DISTANCES: dict[str, dict[str, Any]] = {
    "1k": {"meters": 1000, "split": "1 km", "predictor": None, "label": "1 km"},
    "1mi": {"meters": 1609.344, "split": "1 mile", "predictor": None, "label": "1 mile"},
    "5k": {"meters": 5000, "split": "5 km", "predictor": "time5K", "label": "5 km"},
    "10k": {"meters": 10000, "split": "10 km", "predictor": "time10K", "label": "10 km"},
    "half": {"meters": 21097.5, "split": None, "predictor": "timeHalfMarathon", "label": "Halvmaraton"},
    "marathon": {"meters": 42195, "split": None, "predictor": "timeMarathon", "label": "Maraton"},
}

# Used when goals.json is missing. Add more goals in goals.json with the same fields.
DEFAULT_GOALS: list[dict[str, Any]] = [
    {"id": "5k-goal", "label": "5 km-mål", "distance": "5k", "target": f"{GOAL_5K_SECONDS // 60}:{GOAL_5K_SECONDS % 60:02d}", "date": GOAL_DATE, "primary": True},
    {"id": "1k-sub300", "label": "Sub 3:00 på 1 km", "distance": "1k", "target": "3:00", "date": None},
]


def _pr_for(pr_rows: list[dict[str, Any]], key: str) -> dict[str, Any] | None:
    row = next((item for item in pr_rows if item.get("sport") == "run" and item.get("key") == key), None)
    if not row or row.get("kind") != "time":
        return None
    return {
        "seconds": row["value"],
        "date": row.get("date"),
        "source": "Rettet" if row.get("overridden") else "Garmin PR",
        "note": row.get("note"),
        "garminDisplay": row.get("garminDisplay"),
    }


def build_goals(
    config: list[dict[str, Any]],
    today: date,
    activities: list[dict[str, Any]],
    pr_rows: list[dict[str, Any]],
    prediction_raw: Any = None,
    excluded: set[int] | None = None,
) -> list[dict[str, Any]]:
    """One progress block per configured goal; unknown distances or bad targets are skipped."""
    goals = []
    for item in config or []:
        if not isinstance(item, dict):
            continue
        distance = GOAL_DISTANCES.get(item.get("distance"))
        target = parse_record_value("time", item.get("target"))
        if distance is None or target is None:
            continue
        goal_date = item.get("date") if isinstance(item.get("date"), str) else None
        try:
            if goal_date:
                date.fromisoformat(goal_date)
        except ValueError:
            goal_date = None
        predictions = prediction_rows(prediction_raw, distance["predictor"]) if distance["predictor"] else []
        progress = goal_progress(
            today, activities, _pr_for(pr_rows, item["distance"]), predictions,
            goal_seconds=target, goal_date=goal_date, meters=distance["meters"],
            split_label=distance["split"], excluded=excluded,
        )
        goals.append({
            "id": item.get("id") or item["distance"],
            "label": item.get("label") or f"{distance['label']} på {item.get('target')}",
            "distance": item["distance"],
            "distanceLabel": distance["label"],
            "primary": bool(item.get("primary")),
            "hasPredictor": bool(distance["predictor"]),
            **progress,
        })
    if goals and not any(goal["primary"] for goal in goals):
        goals[0]["primary"] = True
    return goals


def monthly_bests(rows: list[dict[str, Any]], key: str, excluded: set[int] | None = None) -> list[dict[str, Any]]:
    """Fastest split per calendar month from all-time activity rows (record_activity_row)."""
    excluded = excluded or set()
    best: dict[str, dict[str, Any]] = {}
    for row in rows:
        if not row or row.get("id") in excluded or row.get("type") not in RUN_TYPES or not row.get("date"):
            continue
        seconds = (row.get("splits") or {}).get(key)
        if not seconds or seconds <= 0:
            continue
        month = row["date"][:7]
        if month not in best or seconds < best[month]["seconds"]:
            best[month] = {"month": month, "seconds": round(seconds, 1), "date": row["date"],
                           "activityId": row["id"], "name": row.get("name")}
    return [best[month] for month in sorted(best)]


# --- Races (races.json) -----------------------------------------------------

RACE_LEGS = ("swim", "bike", "run")
LEG_LABELS = {"swim": "Svøm", "bike": "Cykel", "run": "Løb", "transitions": "Skift"}
# Standard leg distances in metres per race type. A race can override with "distances_m".
RACE_DISTANCES: dict[str, dict[str, float]] = {
    "ironman": {"swim": 3800, "bike": 180000, "run": 42195},
    "70.3": {"swim": 1900, "bike": 90000, "run": 21097.5},
    "olympic": {"swim": 1500, "bike": 40000, "run": 10000},
    "sprint": {"swim": 750, "bike": 20000, "run": 5000},
    "marathon": {"run": 42195},
    "half": {"run": 21097.5},
    "10k": {"run": 10000},
    "5k": {"run": 5000},
}
LEG_ACTIVITY_TYPES = {
    "swim": {"open_water_swimming", "lap_swimming", "swimming"},
    "bike": {"cycling", "road_biking", "virtual_ride", "indoor_cycling", "gravel_cycling", "mountain_biking"},
    "run": {"running", "trail_running", "track_running", "treadmill_running", "street_running"},
}


def race_type(raw: dict[str, Any]) -> str:
    """Explicit "type", else guessed from the race name."""
    explicit = str(raw.get("type") or "").strip().lower()
    if explicit:
        return explicit
    name = str(raw.get("race") or "").lower()
    if "70.3" in name:
        return "70.3"
    if "ironman" in name:
        return "ironman"
    if "halvmaraton" in name or "half marathon" in name:
        return "half"
    if "maraton" in name or "marathon" in name:
        return "marathon"
    return "other"


def _race_seconds(raw: dict[str, Any], key: str) -> float | None:
    """Seconds from "<key>_s" (number) or "<key>" ("1:03:29")."""
    for value in (raw.get(f"{key}_s"), raw.get(key)):
        seconds = parse_record_value("time", value)
        if seconds:
            return float(seconds)
    return None


def leg_rate(leg: str, seconds: float | None, meters: float | None) -> dict[str, Any] | None:
    """Swim pace per 100 m, bike speed in km/h, run pace per km."""
    if not seconds or not meters:
        return None
    if leg == "swim":
        value = seconds / (meters / 100)
        return {"value": round(value, 1), "unit": "/100 m", "display": clock(value) + " /100 m"}
    if leg == "bike":
        value = (meters / 1000) / (seconds / 3600)
        return {"value": round(value, 2), "unit": "km/h", "display": f"{value:.1f} km/h".replace(".", ",")}
    value = seconds / (meters / 1000)
    return {"value": round(value, 1), "unit": "/km", "display": clock(value) + " /km"}


RUN_RACE_TYPES = {"marathon", "half", "10k", "5k", "ocr", "run"}


def race_legs(kind: str) -> list[str]:
    """Garmin legs that may be linked to a race of this type (runs only for running races)."""
    if kind in RUN_RACE_TYPES:
        return ["run"]
    if kind in {"tt", "bike", "granfondo"}:
        return ["bike"]
    if kind in RACE_DISTANCES:
        return [leg for leg in RACE_LEGS if leg in RACE_DISTANCES[kind]]
    return []


def normalize_race(raw: Any) -> dict[str, Any] | None:
    """One races.json entry -> finish, splits with pace/speed and transitions. None if unusable."""
    if not isinstance(raw, dict):
        return None
    day = raw.get("date")
    finish = _race_seconds(raw, "finish")
    try:
        date.fromisoformat(str(day))
    except ValueError:
        return None
    label = str(raw.get("finish_label") or "").strip() or None
    if not finish and not label:
        return None
    kind = race_type(raw)
    distances = dict(RACE_DISTANCES.get(kind, {}))
    if isinstance(raw.get("distances_m"), dict):
        distances.update({k: float(v) for k, v in raw["distances_m"].items() if num(v) > 0})
    splits: dict[str, Any] = {}
    for leg in RACE_LEGS:
        seconds = _race_seconds(raw, leg)
        if seconds is None:
            continue
        meters = distances.get(leg)
        splits[leg] = {"seconds": seconds, "display": clock(seconds), "meters": meters,
                       "rate": leg_rate(leg, seconds, meters)}
    transitions = _race_seconds(raw, "transitions")
    if transitions is None and finish and all(leg in splits for leg in RACE_LEGS):
        transitions = finish - sum(splits[leg]["seconds"] for leg in RACE_LEGS)
    points = raw.get("points")
    ids = raw.get("activity_ids") if isinstance(raw.get("activity_ids"), dict) else {}
    name = str(raw.get("race") or "Løb")
    return {
        "id": f"{day}-{re.sub(r'[^a-z0-9]+', '-', name.lower()).strip('-')}",
        "race": name,
        "date": day,
        "year": day[:4],
        "type": kind,
        "ageGroup": raw.get("age_group"),
        "finish": finish or None,
        "finishDisplay": label or clock(finish),
        "approx": bool(raw.get("approx")),
        "dateLabel": raw.get("date_label"),
        # Placeholder dates (date_label) never auto-link Garmin activities; pin them with activity_ids.
        "autoLink": bool(raw.get("auto_link", not raw.get("date_label"))),
        "legs": race_legs(kind),
        "bib": raw.get("bib"),
        "place": raw.get("place"),
        "team": raw.get("team"),
        "athlete": raw.get("athlete"),
        "points": points if isinstance(points, (int, float)) and not isinstance(points, bool) else None,
        "splits": splits,
        "transitions": {"seconds": transitions, "display": clock(transitions)} if transitions is not None and transitions >= 0 else None,
        "complete": bool(finish) and all(leg in splits for leg in RACE_LEGS) and transitions is not None,
        "note": raw.get("note"),
        "activityIds": {leg: value for leg, value in ids.items() if leg in RACE_LEGS and isinstance(value, int)},
    }


def compare_races(previous: dict[str, Any], current: dict[str, Any]) -> dict[str, Any]:
    """Deltas per leg (negative = faster) and each leg's share of the total change."""
    finish_delta = current["finish"] - previous["finish"]
    legs = []
    for key in (*RACE_LEGS, "transitions"):
        before = previous["transitions"] if key == "transitions" else previous["splits"].get(key)
        after = current["transitions"] if key == "transitions" else current["splits"].get(key)
        if not before or not after:
            continue
        delta = after["seconds"] - before["seconds"]
        legs.append({
            "key": key,
            "label": LEG_LABELS[key],
            "before": before["seconds"],
            "after": after["seconds"],
            "delta": delta,
            "share": round(delta / finish_delta, 4) if finish_delta else None,
            "beforeRate": before.get("rate"),
            "afterRate": after.get("rate"),
        })
    points = None
    if previous.get("points") is not None and current.get("points") is not None:
        points = current["points"] - previous["points"]
    explained = sum(item["delta"] for item in legs)
    return {
        "previousId": previous["id"],
        "currentId": current["id"],
        "finishDelta": finish_delta,
        "pointsDelta": points,
        "legs": legs,
        "complete": len(legs) == 4 and abs(explained - finish_delta) < 1,
    }


def races_view(raw: Any, activities_by_race: dict[str, dict[str, Any]] | None = None) -> dict[str, Any]:
    """All races newest first, plus the latest race compared with the previous edition of the same race."""
    races = sorted((race for race in (normalize_race(item) for item in raw or []) if race), key=lambda r: r["date"])
    for race in races:
        race["activities"] = (activities_by_race or {}).get(race["id"], {})
    timed = [race for race in races if race["finish"]]
    latest = timed[-1] if timed else None
    previous = None
    if latest:
        earlier = [race for race in timed[:-1]]
        previous = next((race for race in reversed(earlier) if race["race"] == latest["race"]), None)
        if previous is None:
            previous = next((race for race in reversed(earlier) if race["type"] == latest["type"]), None)
    return {
        "races": list(reversed(races)),
        "latestId": latest["id"] if latest else None,
        "previousId": previous["id"] if previous else None,
        "comparison": compare_races(previous, latest) if latest and previous else None,
        "count": len(races),
    }


def leg_activity_row(raw: Any, parent_name: str | None = None) -> dict[str, Any] | None:
    """Fields for a race leg from an activity-list entry or a get_activity detail."""
    if not isinstance(raw, dict) or not raw.get("activityId"):
        return None
    summary = raw.get("summaryDTO") if isinstance(raw.get("summaryDTO"), dict) else raw
    type_block = raw.get("activityType") or raw.get("activityTypeDTO") or {}
    kind = type_block.get("typeKey") if isinstance(type_block, dict) else None
    activity_id = raw["activityId"]
    name = raw.get("activityName")
    power = num(summary.get("averagePower") or summary.get("avgPower")) or None
    norm = num(summary.get("normalizedPower") or summary.get("normPower")) or None
    return {
        "id": activity_id,
        "name": " · ".join(part for part in (parent_name, name) if part) or None,
        "type": kind,
        "duration": num(summary.get("duration")) or None,
        "distance": num(summary.get("distance")) or None,
        "avgHr": num(summary.get("averageHR")) or None,
        "maxHr": num(summary.get("maxHR")) or None,
        "avgPower": power,
        "normPower": norm,
        "url": activity_url(activity_id),
    }


def match_race_legs(rows: list[dict[str, Any]], explicit: dict[str, int] | None = None) -> dict[str, dict[str, Any]]:
    """Pick one Garmin activity per leg: explicit ids first, else the recording with power, then the longest."""
    explicit = explicit or {}
    legs: dict[str, dict[str, Any]] = {}
    for leg in RACE_LEGS:
        if leg in explicit:
            hit = next((row for row in rows if row and row["id"] == explicit[leg]), None)
            if hit:
                legs[leg] = hit
            continue
        candidates = [row for row in rows if row and row.get("type") in LEG_ACTIVITY_TYPES[leg]]
        if candidates:
            legs[leg] = max(candidates, key=lambda row: (row.get("avgPower") is not None, row.get("duration") or 0))
    return legs
