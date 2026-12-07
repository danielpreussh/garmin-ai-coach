"""Build and summarise structured Garmin running workouts (workout-service JSON).

Pure functions only: no network. server.py does the upload/schedule calls.

Step spec (what the MCP tool accepts):
  {"type": "warmup" | "interval" | "recovery" | "cooldown" | "rest",
   one end condition: "distance_m" | "distance_km" | "duration_s" | "lap_button": true,
   optional target: "pace": "3:24-3:32" (min/km range or single "3:28") | "hr": [low, high] bpm | "hr_zone": 1-5,
   optional "description": str}
  {"type": "repeat", "times": 6, "steps": [...]}
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

PREFIX = "DP 5K:"
MAX_NAME = 80
MAX_STEPS = 60
MAX_DEPTH = 2
DEFAULT_PACE_S = 300  # 5:00/km, used only for duration estimates without a pace target

STEP_TYPES = {
    "warmup": (1, "warmup"),
    "cooldown": (2, "cooldown"),
    "interval": (3, "interval"),
    "recovery": (4, "recovery"),
    "rest": (5, "rest"),
}
REPEAT_TYPE = {"stepTypeId": 6, "stepTypeKey": "repeat", "displayOrder": 6}
CONDITIONS = {
    "lap.button": {"conditionTypeId": 1, "conditionTypeKey": "lap.button", "displayOrder": 1, "displayable": True},
    "time": {"conditionTypeId": 2, "conditionTypeKey": "time", "displayOrder": 2, "displayable": True},
    "distance": {"conditionTypeId": 3, "conditionTypeKey": "distance", "displayOrder": 3, "displayable": True},
    "iterations": {"conditionTypeId": 7, "conditionTypeKey": "iterations", "displayOrder": 7, "displayable": False},
}
TARGETS = {
    "none": {"workoutTargetTypeId": 1, "workoutTargetTypeKey": "no.target", "displayOrder": 1},
    "hr": {"workoutTargetTypeId": 4, "workoutTargetTypeKey": "heart.rate.zone", "displayOrder": 4},
    "pace": {"workoutTargetTypeId": 6, "workoutTargetTypeKey": "pace.zone", "displayOrder": 6},
}
RUNNING = {"sportTypeId": 1, "sportTypeKey": "running", "displayOrder": 1}
_PACE = re.compile(r"^\s*(\d{1,2}):([0-5]\d)\s*$")


class WorkoutError(ValueError):
    """Invalid workout input."""


def workout_name(name: str) -> str:
    name = " ".join(str(name or "").split())
    if not name:
        raise WorkoutError("name is required")
    if not name.startswith(PREFIX):
        name = f"{PREFIX} {name}"
    if len(name) > MAX_NAME:
        raise WorkoutError(f"name is longer than {MAX_NAME} characters")
    return name


def parse_pace(text: str) -> int:
    """'3:28' (min/km) -> seconds per km."""
    match = _PACE.match(str(text))
    if not match:
        raise WorkoutError(f"pace must look like 3:28 (min/km), got {text!r}")
    seconds = int(match.group(1)) * 60 + int(match.group(2))
    if not 150 <= seconds <= 600:
        raise WorkoutError(f"pace {text} is outside 2:30-10:00 min/km")
    return seconds


def pace_range(value: Any) -> tuple[int, int]:
    """'3:24-3:32', ['3:24','3:32'] or '3:28' -> (fast_s, slow_s) per km."""
    if isinstance(value, (list, tuple)):
        parts = list(value)
    else:
        parts = re.split(r"\s*[-–]\s*", str(value).replace("/km", "").strip())
    if len(parts) == 1:
        parts = parts * 2
    if len(parts) != 2:
        raise WorkoutError(f"pace range must be 'm:ss-m:ss', got {value!r}")
    fast, slow = sorted(parse_pace(p) for p in parts)
    return fast, slow


def fmt_pace(seconds: float) -> str:
    seconds = round(seconds)
    return f"{seconds // 60}:{seconds % 60:02d}"


def _end_condition(spec: dict[str, Any]) -> tuple[str, float | None]:
    keys = [k for k in ("distance_m", "distance_km", "duration_s", "lap_button") if spec.get(k) not in (None, False)]
    if len(keys) != 1:
        raise WorkoutError(f"step needs exactly one of distance_m, distance_km, duration_s, lap_button: {spec}")
    key = keys[0]
    if key == "lap_button":
        return "lap.button", None
    try:
        value = float(spec[key])
    except (TypeError, ValueError) as exc:
        raise WorkoutError(f"{key} must be a number") from exc
    if key == "duration_s":
        if not 5 <= value <= 6 * 3600:
            raise WorkoutError("duration_s must be between 5 s and 6 h")
        return "time", value
    metres = value * 1000 if key == "distance_km" else value
    if not 50 <= metres <= 50000:
        raise WorkoutError("distance must be between 50 m and 50 km")
    return "distance", metres


def _target(spec: dict[str, Any]) -> dict[str, Any]:
    keys = [k for k in ("pace", "hr", "hr_zone") if spec.get(k) not in (None, "", [])]
    if len(keys) > 1:
        raise WorkoutError("use only one of pace, hr, hr_zone per step")
    if not keys:
        return {"targetType": dict(TARGETS["none"])}
    key = keys[0]
    if key == "pace":
        fast, slow = pace_range(spec["pace"])
        # Garmin stores pace targets as speed in m/s; valueOne is the slower end.
        return {"targetType": dict(TARGETS["pace"]), "targetValueOne": round(1000 / slow, 4),
                "targetValueTwo": round(1000 / fast, 4)}
    if key == "hr_zone":
        zone = spec["hr_zone"]
        if not isinstance(zone, int) or isinstance(zone, bool) or not 1 <= zone <= 5:
            raise WorkoutError("hr_zone must be an integer 1-5")
        return {"targetType": dict(TARGETS["hr"]), "zoneNumber": zone}
    hr = spec["hr"]
    if not isinstance(hr, (list, tuple)) or len(hr) != 2:
        raise WorkoutError("hr must be [low, high] in bpm")
    low, high = sorted(int(v) for v in hr)
    if low < 60 or high > 220:
        raise WorkoutError("hr must be within 60-220 bpm")
    return {"targetType": dict(TARGETS["hr"]), "targetValueOne": low, "targetValueTwo": high}


class _Builder:
    def __init__(self) -> None:
        self.order = 0
        self.child = 0

    def step(self, spec: dict[str, Any], depth: int, child: int | None) -> dict[str, Any]:
        if not isinstance(spec, dict):
            raise WorkoutError("each step must be an object")
        kind = str(spec.get("type", "")).lower()
        self.order += 1
        if self.order > MAX_STEPS:
            raise WorkoutError(f"too many steps (max {MAX_STEPS})")
        if kind == "repeat":
            if depth >= MAX_DEPTH:
                raise WorkoutError("repeat groups can only be nested one level")
            times = spec.get("times")
            if not isinstance(times, int) or isinstance(times, bool) or not 1 <= times <= 50:
                raise WorkoutError("repeat 'times' must be an integer 1-50")
            inner = spec.get("steps")
            if not isinstance(inner, list) or not inner:
                raise WorkoutError("repeat needs a non-empty 'steps' list")
            self.child += 1
            group_child = self.child
            order = self.order
            steps = [self.step(s, depth + 1, group_child) for s in inner]
            return {"type": "RepeatGroupDTO", "stepOrder": order, "stepType": dict(REPEAT_TYPE),
                    "childStepId": group_child, "numberOfIterations": times, "smartRepeat": False,
                    "endCondition": dict(CONDITIONS["iterations"]), "endConditionValue": float(times),
                    "workoutSteps": steps}
        if kind not in STEP_TYPES:
            raise WorkoutError(f"unknown step type {kind!r}; use warmup, interval, recovery, cooldown, rest or repeat")
        type_id, type_key = STEP_TYPES[kind]
        condition, value = _end_condition(spec)
        out: dict[str, Any] = {"type": "ExecutableStepDTO", "stepOrder": self.order,
                               "stepType": {"stepTypeId": type_id, "stepTypeKey": type_key, "displayOrder": type_id},
                               "endCondition": dict(CONDITIONS[condition])}
        if value is not None:
            out["endConditionValue"] = value
        if condition == "distance":
            out["preferredEndConditionUnit"] = {"unitKey": "kilometer"}
        out.update(_target(spec))
        if child is not None:
            out["childStepId"] = child
        description = spec.get("description")
        if description:
            out["description"] = str(description)[:200]
        return out


def _estimate(steps: list[dict[str, Any]]) -> tuple[float, float]:
    """(seconds, metres) for a built step list."""
    seconds = metres = 0.0
    for s in steps:
        if s["type"] == "RepeatGroupDTO":
            sec, met = _estimate(s["workoutSteps"])
            seconds += sec * s["numberOfIterations"]
            metres += met * s["numberOfIterations"]
            continue
        key = s["endCondition"]["conditionTypeKey"]
        speed = None
        if s["targetType"]["workoutTargetTypeKey"] == "pace.zone":
            speed = (s["targetValueOne"] + s["targetValueTwo"]) / 2
        if key == "time":
            seconds += s["endConditionValue"]
            metres += s["endConditionValue"] * (speed or 1000 / DEFAULT_PACE_S)
        elif key == "distance":
            metres += s["endConditionValue"]
            seconds += s["endConditionValue"] / (speed or 1000 / DEFAULT_PACE_S)
    return seconds, metres


def build_running_workout(name: str, steps: list[dict[str, Any]], description: str | None = None) -> dict[str, Any]:
    """Validate a step spec and return the workout-service JSON for upload."""
    if not isinstance(steps, list) or not steps:
        raise WorkoutError("steps must be a non-empty list")
    builder = _Builder()
    built = [builder.step(s, 0, None) for s in steps]
    seconds, metres = _estimate(built)
    workout = {"workoutName": workout_name(name), "sportType": dict(RUNNING),
               "estimatedDurationInSecs": int(round(seconds)), "estimatedDistanceInMeters": round(metres),
               "workoutSegments": [{"segmentOrder": 1, "sportType": dict(RUNNING), "workoutSteps": built}]}
    if description:
        workout["description"] = str(description)[:1000]
    return workout


def _describe_step(s: dict[str, Any]) -> str:
    if s.get("type") == "RepeatGroupDTO" or s.get("stepType", {}).get("stepTypeKey") == "repeat":
        inner = " + ".join(_describe_step(c) for c in s.get("workoutSteps", []))
        return f"{int(s.get('numberOfIterations') or 0)}× ({inner})"
    kind = s.get("stepType", {}).get("stepTypeKey", "step")
    cond = (s.get("endCondition") or {}).get("conditionTypeKey")
    value = s.get("endConditionValue")
    if cond == "distance" and value:
        end = f"{value / 1000:g} km" if value >= 1000 else f"{value:g} m"
    elif cond == "time" and value:
        end = f"{value:g} s" if value < 120 else f"{value / 60:g} min"
    else:
        end = "lap-knap"
    target = (s.get("targetType") or {}).get("workoutTargetTypeKey")
    text = f"{kind} {end}"
    one, two = s.get("targetValueOne"), s.get("targetValueTwo")
    if target == "pace.zone" and one and two:
        text += f" @ {fmt_pace(1000 / two)}–{fmt_pace(1000 / one)}/km"
    elif target == "heart.rate.zone":
        text += f" @ puls zone {s['zoneNumber']}" if s.get("zoneNumber") else f" @ puls {one:g}–{two:g}"
    if s.get("description"):
        text += f" ({s['description']})"
    return text


def summarize_workout(workout: dict[str, Any]) -> dict[str, Any]:
    """Compact view of a workout (built or as returned by Garmin)."""
    steps = [st for seg in workout.get("workoutSegments") or [] for st in seg.get("workoutSteps") or []]
    return {"workoutId": workout.get("workoutId"), "name": workout.get("workoutName"),
            "estimatedDurationMin": round((workout.get("estimatedDurationInSecs") or 0) / 60, 1),
            "estimatedDistanceKm": round((workout.get("estimatedDistanceInMeters") or 0) / 1000, 2) or None,
            "steps": [_describe_step(s) for s in steps]}


def parse_date(value: str, field: str = "date") -> date:
    try:
        return datetime.strptime(str(value), "%Y-%m-%d").date()
    except ValueError as exc:
        raise WorkoutError(f"{field} must be YYYY-MM-DD") from exc


def positive_id(value: Any, field: str) -> int:
    try:
        number = int(value)
    except (TypeError, ValueError) as exc:
        raise WorkoutError(f"{field} must be a positive integer") from exc
    if number <= 0 or isinstance(value, bool):
        raise WorkoutError(f"{field} must be a positive integer")
    return number


def months_between(start: date, end: date) -> list[tuple[int, int]]:
    out, year, month = [], start.year, start.month
    while (year, month) <= (end.year, end.month):
        out.append((year, month))
        year, month = (year + 1, 1) if month == 12 else (year, month + 1)
    return out


def compact_scheduled(raw_months: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
    """Scheduled workouts from get_scheduled_workouts month payloads, filtered to [start, end]."""
    seen, out = set(), []
    for payload in raw_months:
        for item in (payload or {}).get("calendarItems") or []:
            if item.get("itemType") != "workout":
                continue
            day = str(item.get("date") or "")[:10]
            if not day or not start.isoformat() <= day <= end.isoformat():
                continue
            key = item.get("id")
            if key in seen:
                continue
            seen.add(key)
            out.append({"scheduledWorkoutId": item.get("id"), "workoutId": item.get("workoutId"),
                        "date": day, "name": item.get("title"), "sport": item.get("sportTypeKey"),
                        "dp5k": str(item.get("title") or "").startswith(PREFIX)})
    return sorted(out, key=lambda r: (r["date"], str(r["name"])))


def is_dp_workout(name: Any) -> bool:
    return str(name or "").startswith(PREFIX)


TEST_SESSION = {
    "name": "6×800 m @3:28",
    "description": "5K-plan uge 1 · tirsdag 13. okt 2026. 800 m-gentagelser lige over målfarten 3:30/km.",
    "steps": [
        {"type": "warmup", "distance_km": 2.5, "pace": "5:00-5:20",
         "description": "Rolig + 4×20 s strides til sidst"},
        {"type": "repeat", "times": 6, "steps": [
            {"type": "interval", "distance_m": 800, "pace": "3:24-3:32"},
            {"type": "recovery", "duration_s": 90, "description": "Jog"},
        ]},
        {"type": "cooldown", "distance_km": 2, "description": "Rolig jog"},
    ],
}
