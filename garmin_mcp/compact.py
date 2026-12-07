"""Pure helpers that shrink Garmin Connect payloads for MCP tool output.

Nothing here makes network calls. Account ids, device ids, GPS coordinates
and large per-reading time series are dropped so tool results stay small.
"""

from __future__ import annotations

import json
import math
import os
import re
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

_ACTIVITY_TYPE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value):
        return None
    return float(value)


def _round(value: Any, digits: int = 1) -> float | int | None:
    number = _num(value)
    if number is None:
        return None
    if digits == 0:
        return int(round(number))
    return round(number, digits)


def parse_date(value: str | None, name: str = "date") -> date:
    """Parse YYYY-MM-DD, defaulting to today's local date."""
    if value is None or value == "":
        return datetime.now().astimezone().date()
    if not isinstance(value, str):
        raise ValueError(f"{name} must be a YYYY-MM-DD string")
    try:
        return date.fromisoformat(value)
    except ValueError as exc:
        raise ValueError(f"{name} must be a YYYY-MM-DD string") from exc


def date_range(start: str | None, end: str | None, max_days: int) -> tuple[str, str]:
    """Validate an inclusive date range; a missing end equals start, both default to today."""
    first = parse_date(start, "start")
    last = parse_date(end, "end") if end else first
    if last < first:
        raise ValueError("end must be on or after start")
    if (last - first).days + 1 > max_days:
        raise ValueError(f"date range may span at most {max_days} days")
    return first.isoformat(), last.isoformat()


def validate_activity_type(value: str | None) -> str | None:
    """Accept Garmin activity type keys such as 'running' or 'trail_running'."""
    if value is None or value == "":
        return None
    if not isinstance(value, str) or not _ACTIVITY_TYPE.match(value):
        raise ValueError("activity_type must be a Garmin type key such as 'running'")
    return value


def pace(speed_mps: Any) -> str | None:
    """Format metres per second as a min:sec per km string."""
    speed = _num(speed_mps)
    if speed is None or speed <= 0.3:
        return None
    seconds = int(round(1000 / speed))
    return f"{seconds // 60}:{seconds % 60:02d}"


def pace_from(distance_m: Any, duration_s: Any) -> str | None:
    distance = _num(distance_m)
    duration = _num(duration_s)
    if not distance or not duration or distance <= 0:
        return None
    return pace(distance / duration)


def clock(seconds: Any) -> str | None:
    """Format seconds as h:mm:ss or m:ss."""
    value = _num(seconds)
    if value is None or value < 0:
        return None
    total = int(round(value))
    hours, rest = divmod(total, 3600)
    minutes, secs = divmod(rest, 60)
    if hours:
        return f"{hours}:{minutes:02d}:{secs:02d}"
    return f"{minutes}:{secs:02d}"


def local_from_shifted_ms(value: Any) -> str | None:
    """Garmin '...TimestampLocal' millis are local wall time encoded as UTC."""
    number = _num(value)
    if number is None or number <= 0:
        return None
    return datetime.fromtimestamp(number / 1000, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M")


def _short_time(value: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 16:
        return None
    return value[:16].replace(" ", "T")


def _gmt_plus_offset(value: Any, offset_ms: Any) -> str | None:
    if not isinstance(value, str) or len(value) < 19:
        return None
    try:
        stamp = datetime.fromisoformat(value[:19])
    except ValueError:
        return None
    offset = _num(offset_ms) or 0.0
    return (stamp + timedelta(milliseconds=offset)).strftime("%Y-%m-%dT%H:%M")


# --- HRV -----------------------------------------------------------------


def _hrv_row(row: dict[str, Any]) -> dict[str, Any]:
    baseline = row.get("baseline") if isinstance(row.get("baseline"), dict) else {}
    return {
        "date": row.get("calendarDate"),
        "lastNightAvg": row.get("lastNightAvg"),
        "lastNight5MinHigh": row.get("lastNight5MinHigh"),
        "weeklyAvg": row.get("weeklyAvg"),
        "status": row.get("status"),
        "baselineLow": baseline.get("balancedLow"),
        "baselineHigh": baseline.get("balancedUpper"),
        "lowUpper": baseline.get("lowUpper"),
    }


def compact_hrv(day_payload: Any, range_payload: Any = None) -> dict[str, Any] | None:
    """One night of HRV plus optional daily history, without per-reading arrays."""
    if not isinstance(day_payload, dict) or not isinstance(day_payload.get("hrvSummary"), dict):
        return None
    summary = day_payload["hrvSummary"]
    result = _hrv_row(summary)
    result["feedbackPhrase"] = summary.get("feedbackPhrase")
    values = [
        item.get("hrvValue")
        for item in day_payload.get("hrvReadings") or []
        if isinstance(item, dict) and _num(item.get("hrvValue")) is not None
    ]
    result["readings"] = {
        "count": len(values),
        "min": min(values) if values else None,
        "max": max(values) if values else None,
    }
    result["sleepStart"] = _short_time(day_payload.get("sleepStartTimestampLocal"))
    result["sleepEnd"] = _short_time(day_payload.get("sleepEndTimestampLocal"))
    if range_payload is not None:
        rows = range_payload.get("hrvSummaries") if isinstance(range_payload, dict) else None
        history = [_hrv_row(row) for row in rows or [] if isinstance(row, dict)]
        history = [row for row in history if row["lastNightAvg"] is not None or row["weeklyAvg"] is not None]
        history.sort(key=lambda row: row["date"] or "")
        result["history"] = [
            {key: row[key] for key in ("date", "lastNightAvg", "weeklyAvg", "status")} for row in history
        ]
    return result


# --- Training readiness ---------------------------------------------------

_READINESS_FACTORS = ("sleepScore", "recoveryTime", "acwr", "stressHistory", "hrv", "sleepHistory")


def compact_readiness(payload: Any) -> dict[str, Any] | None:
    """Morning (or latest) training readiness with factor percentages."""
    if isinstance(payload, list):
        rows = [row for row in payload if isinstance(row, dict)]
        if not rows:
            return None
        morning = [row for row in rows if row.get("inputContext") == "AFTER_WAKEUP_RESET"]
        pool = morning or rows
        payload = max(pool, key=lambda row: str(row.get("timestampLocal") or row.get("timestamp") or ""))
    if not isinstance(payload, dict) or payload.get("score") is None:
        return None
    factors = {}
    for key in _READINESS_FACTORS:
        factors[key] = {
            "percent": payload.get(f"{key}FactorPercent"),
            "feedback": payload.get(f"{key}FactorFeedback"),
        }
    return {
        "date": payload.get("calendarDate"),
        "time": _short_time(payload.get("timestampLocal")),
        "score": payload.get("score"),
        "level": payload.get("level"),
        "feedbackShort": payload.get("feedbackShort"),
        "feedbackLong": payload.get("feedbackLong"),
        "context": payload.get("inputContext"),
        "sleepScore": payload.get("sleepScore"),
        "recoveryTimeMinutes": payload.get("recoveryTime"),
        "acuteLoad": payload.get("acuteLoad"),
        "hrvWeeklyAverage": payload.get("hrvWeeklyAverage"),
        "factors": factors,
    }


# --- Training status ------------------------------------------------------


def _primary_node(mapping: Any) -> dict[str, Any]:
    if not isinstance(mapping, dict):
        return {}
    nodes = [node for node in mapping.values() if isinstance(node, dict)]
    if not nodes:
        return {}
    for node in nodes:
        if node.get("primaryTrainingDevice"):
            return node
    return nodes[0]


def compact_training_status(payload: Any) -> dict[str, Any] | None:
    """Training status, acute/chronic load, load focus and VO2 max."""
    if not isinstance(payload, dict):
        return None
    status_block = payload.get("mostRecentTrainingStatus") or {}
    node = _primary_node(status_block.get("latestTrainingStatusData") if isinstance(status_block, dict) else None)
    acute = node.get("acuteTrainingLoadDTO") or {}
    balance_block = payload.get("mostRecentTrainingLoadBalance") or {}
    balance = _primary_node(
        balance_block.get("metricsTrainingLoadBalanceDTOMap") if isinstance(balance_block, dict) else None
    )
    vo2_block = payload.get("mostRecentVO2Max") or {}
    generic = vo2_block.get("generic") if isinstance(vo2_block, dict) else None
    generic = generic if isinstance(generic, dict) else {}
    cycling = vo2_block.get("cycling") if isinstance(vo2_block, dict) else None
    cycling = cycling if isinstance(cycling, dict) else {}

    def focus(prefix: str) -> dict[str, Any]:
        return {
            "load": _round(balance.get(f"monthlyLoad{prefix}"), 0),
            "targetMin": balance.get(f"monthlyLoad{prefix}TargetMin"),
            "targetMax": balance.get(f"monthlyLoad{prefix}TargetMax"),
        }

    return {
        "date": node.get("calendarDate"),
        "status": node.get("trainingStatusFeedbackPhrase"),
        "sport": node.get("sport"),
        "fitnessTrend": node.get("fitnessTrend"),
        "trainingPaused": node.get("trainingPaused"),
        "load": {
            "acute": acute.get("dailyTrainingLoadAcute"),
            "chronic": acute.get("dailyTrainingLoadChronic"),
            "chronicMin": acute.get("minTrainingLoadChronic"),
            "chronicMax": acute.get("maxTrainingLoadChronic"),
            "acwr": acute.get("dailyAcuteChronicWorkloadRatio"),
            "acwrStatus": acute.get("acwrStatus"),
        },
        "loadFocus": {
            "feedback": balance.get("trainingBalanceFeedbackPhrase"),
            "aerobicLow": focus("AerobicLow"),
            "aerobicHigh": focus("AerobicHigh"),
            "anaerobic": focus("Anaerobic"),
        }
        if balance
        else None,
        "vo2max": {
            "running": generic.get("vo2MaxPreciseValue") or generic.get("vo2MaxValue"),
            "date": generic.get("calendarDate"),
            "cycling": cycling.get("vo2MaxPreciseValue") or cycling.get("vo2MaxValue"),
        },
    }


# --- Body Battery ---------------------------------------------------------


def _battery_levels(pairs: Any) -> list[float]:
    levels = []
    for item in pairs or []:
        if isinstance(item, (list, tuple)) and len(item) >= 2:
            level = _num(item[1])
            if level is not None:
                levels.append(level)
    return levels


def compact_body_battery(payload: Any) -> list[dict[str, Any]]:
    """Per-day Body Battery charge, drain, range and events."""
    days = []
    for day in payload or []:
        if not isinstance(day, dict):
            continue
        levels = _battery_levels(day.get("bodyBatteryValuesArray"))
        events = []
        for event in day.get("bodyBatteryActivityEvent") or []:
            if not isinstance(event, dict):
                continue
            duration = _num(event.get("durationInMilliseconds"))
            events.append(
                {
                    "type": event.get("eventType"),
                    "start": _gmt_plus_offset(event.get("eventStartTimeGmt"), event.get("timezoneOffset")),
                    "minutes": int(round(duration / 60000)) if duration is not None else None,
                    "impact": event.get("bodyBatteryImpact"),
                    "feedback": event.get("shortFeedback"),
                }
            )
        end_of_day = day.get("endOfDayBodyBatteryDynamicFeedbackEvent") or {}
        days.append(
            {
                "date": day.get("date"),
                "charged": day.get("charged"),
                "drained": day.get("drained"),
                "high": _round(max(levels), 0) if levels else None,
                "low": _round(min(levels), 0) if levels else None,
                "first": _round(levels[0], 0) if levels else None,
                "latest": _round(levels[-1], 0) if levels else None,
                "events": events,
                "endOfDayFeedback": end_of_day.get("feedbackShortType") if isinstance(end_of_day, dict) else None,
            }
        )
    return days


# --- Sleep ----------------------------------------------------------------


def compact_sleep(payload: Any) -> dict[str, Any] | None:
    """Sleep score, durations, stages and overnight recovery numbers."""
    if not isinstance(payload, dict):
        return None
    dto = payload.get("dailySleepDTO") or {}
    if not isinstance(dto, dict) or not dto:
        return None
    scores = dto.get("sleepScores") or {}
    overall = scores.get("overall") or {}
    need = dto.get("sleepNeed") if isinstance(dto.get("sleepNeed"), dict) else {}

    def qualifier(key: str) -> str | None:
        block = scores.get(key) or {}
        return block.get("qualifierKey") if isinstance(block, dict) else None

    return {
        "date": dto.get("calendarDate"),
        "score": overall.get("value"),
        "qualifier": overall.get("qualifierKey"),
        "start": local_from_shifted_ms(dto.get("sleepStartTimestampLocal")),
        "end": local_from_shifted_ms(dto.get("sleepEndTimestampLocal")),
        "sleepSeconds": dto.get("sleepTimeSeconds"),
        "sleep": clock(dto.get("sleepTimeSeconds")),
        "napSeconds": dto.get("napTimeSeconds"),
        "stages": {
            "deepSeconds": dto.get("deepSleepSeconds"),
            "lightSeconds": dto.get("lightSleepSeconds"),
            "remSeconds": dto.get("remSleepSeconds"),
            "awakeSeconds": dto.get("awakeSleepSeconds"),
            "deepPct": (scores.get("deepPercentage") or {}).get("value"),
            "lightPct": (scores.get("lightPercentage") or {}).get("value"),
            "remPct": (scores.get("remPercentage") or {}).get("value"),
        },
        "qualifiers": {
            key: qualifier(key)
            for key in (
                "totalDuration",
                "deepPercentage",
                "remPercentage",
                "lightPercentage",
                "awakeCount",
                "restlessness",
                "stress",
            )
        },
        "awakeCount": dto.get("awakeCount"),
        "restlessMoments": payload.get("restlessMomentsCount"),
        "avgSleepStress": dto.get("avgSleepStress"),
        "avgHeartRate": dto.get("avgHeartRate"),
        "restingHeartRate": payload.get("restingHeartRate"),
        "avgOvernightHrv": payload.get("avgOvernightHrv"),
        "hrvStatus": payload.get("hrvStatus"),
        "bodyBatteryChange": payload.get("bodyBatteryChange"),
        "avgSpO2": dto.get("averageSpO2Value"),
        "avgRespiration": dto.get("averageRespirationValue"),
        "skinTempDeviationC": payload.get("avgSkinTempDeviationC"),
        "feedback": dto.get("sleepScoreFeedback"),
        "insight": dto.get("sleepScoreInsight"),
        "sleepNeedMinutes": need.get("actual"),
    }


# --- Activities -----------------------------------------------------------


def _type_key(raw: dict[str, Any]) -> str | None:
    block = raw.get("activityType") or raw.get("activityTypeDTO") or {}
    return block.get("typeKey") if isinstance(block, dict) else None


def compact_activity_row(raw: Any) -> dict[str, Any] | None:
    """One activity-list entry without owner, GPS or device fields."""
    if not isinstance(raw, dict):
        return None
    zones = [_round(raw.get(f"hrTimeInZone_{index}"), 0) for index in range(1, 6)]
    distance = _num(raw.get("distance"))
    return {
        "id": raw.get("activityId"),
        "name": raw.get("activityName"),
        "type": _type_key(raw),
        "start": _short_time(raw.get("startTimeLocal")),
        "distanceKm": round(distance / 1000, 2) if distance else None,
        "duration": clock(raw.get("duration")),
        "moving": clock(raw.get("movingDuration")),
        "pace": pace(raw.get("averageSpeed")),
        "avgHr": _round(raw.get("averageHR"), 0),
        "maxHr": _round(raw.get("maxHR"), 0),
        "cadence": _round(raw.get("averageRunningCadenceInStepsPerMinute"), 0),
        "elevGain": _round(raw.get("elevationGain"), 0),
        "avgPower": _round(raw.get("avgPower"), 0),
        "aerobicTE": _round(raw.get("aerobicTrainingEffect"), 1),
        "anaerobicTE": _round(raw.get("anaerobicTrainingEffect"), 1),
        "teLabel": raw.get("trainingEffectLabel"),
        "load": _round(raw.get("activityTrainingLoad"), 0),
        "hrZoneSeconds": zones if any(zones) else None,
    }


def compact_activities(payload: Any, limit: int = 100) -> list[dict[str, Any]]:
    rows = [row for row in (compact_activity_row(item) for item in payload or []) if row]
    rows.sort(key=lambda row: row["start"] or "")
    return rows[-limit:] if len(rows) > limit else rows


def compact_lap(lap: Any) -> dict[str, Any] | None:
    if not isinstance(lap, dict):
        return None
    distance = _num(lap.get("distance"))
    duration = _num(lap.get("duration"))
    speed = _num(lap.get("averageSpeed")) or (
        distance / duration if distance and duration and duration > 0 else None
    )
    pace_seconds = round(1000 / speed, 1) if speed and speed > 0 else None
    return {
        "lap": lap.get("lapIndex"),
        "type": lap.get("intensityType"),
        "distanceM": _round(distance, 0),
        "duration": clock(lap.get("duration")),
        "pace": pace(speed),
        "paceSecondsPerKm": pace_seconds,
        "gap": pace(lap.get("avgGradeAdjustedSpeed")),
        "avgHr": _round(lap.get("averageHR"), 0),
        "maxHr": _round(lap.get("maxHR"), 0),
        "cadence": _round(lap.get("averageRunCadence"), 0),
        "elevGain": _round(lap.get("elevationGain"), 0),
        "elevLoss": _round(lap.get("elevationLoss"), 0),
        "power": _round(lap.get("averagePower"), 0),
    }


def compact_hr_zones(payload: Any) -> list[dict[str, Any]] | None:
    if not isinstance(payload, list):
        return None
    zones = []
    for zone in payload:
        if not isinstance(zone, dict):
            continue
        zones.append(
            {
                "zone": zone.get("zoneNumber"),
                "fromBpm": zone.get("zoneLowBoundary"),
                "seconds": _round(zone.get("secsInZone"), 0),
                "time": clock(zone.get("secsInZone")),
            }
        )
    return zones or None


def compact_activity_details(activity: Any, splits: Any = None, hr_zones: Any = None) -> dict[str, Any] | None:
    """Activity summary, laps and HR-zone time without GPS or account fields."""
    if not isinstance(activity, dict):
        return None
    summary = activity.get("summaryDTO") or {}
    distance = _num(summary.get("distance"))
    laps_raw = splits.get("lapDTOs") if isinstance(splits, dict) else None
    laps = [row for row in (compact_lap(lap) for lap in laps_raw or []) if row]
    return {
        "id": activity.get("activityId"),
        "name": activity.get("activityName"),
        "type": _type_key(activity),
        "start": _short_time(summary.get("startTimeLocal")),
        "location": activity.get("locationName"),
        "summary": {
            "distanceKm": round(distance / 1000, 2) if distance else None,
            "duration": clock(summary.get("duration")),
            "moving": clock(summary.get("movingDuration")),
            "elapsed": clock(summary.get("elapsedDuration")),
            "pace": pace(summary.get("averageSpeed")),
            "movingPace": pace(summary.get("averageMovingSpeed")),
            "gap": pace(summary.get("avgGradeAdjustedSpeed")),
            "avgHr": _round(summary.get("averageHR"), 0),
            "maxHr": _round(summary.get("maxHR"), 0),
            "cadence": _round(summary.get("averageRunCadence"), 0),
            "elevGain": _round(summary.get("elevationGain"), 0),
            "elevLoss": _round(summary.get("elevationLoss"), 0),
            "avgPower": _round(summary.get("averagePower"), 0),
            "normPower": _round(summary.get("normalizedPower"), 0),
            "strideCm": _round(summary.get("strideLength"), 0),
            "gctMs": _round(summary.get("groundContactTime"), 0),
            "aerobicTE": _round(summary.get("trainingEffect"), 1),
            "anaerobicTE": _round(summary.get("anaerobicTrainingEffect"), 1),
            "teLabel": summary.get("trainingEffectLabel"),
            "load": _round(summary.get("activityTrainingLoad"), 0),
            "calories": _round(summary.get("calories"), 0),
            "bodyBatteryChange": summary.get("differenceBodyBattery"),
            "staminaStart": _round(summary.get("beginPotentialStamina"), 0),
            "staminaEnd": _round(summary.get("endPotentialStamina"), 0),
        },
        "hrZones": compact_hr_zones(hr_zones),
        "laps": laps,
    }


def _metric_index(details: dict[str, Any]) -> dict[str, int]:
    index = {}
    for descriptor in details.get("metricDescriptors") or []:
        if isinstance(descriptor, dict) and isinstance(descriptor.get("metricsIndex"), int):
            index[str(descriptor.get("key"))] = descriptor["metricsIndex"]
    return index


def km_splits(
    details: Any,
    split_m: float = 1000.0,
    min_last_m: float = 50.0,
    elev_hysteresis_m: float = 1.0,
) -> list[dict[str, Any]]:
    """Per-kilometre splits computed from an activity's per-sample detail metrics.

    Split times are interpolated at each exact kilometre mark on the timer
    duration (sumDuration), so pauses are excluded like Garmin's own splits.
    """
    if not isinstance(details, dict):
        return []
    index = _metric_index(details)
    if "sumDistance" not in index or "sumDuration" not in index:
        return []

    def pick(metrics: list[Any], key: str) -> float | None:
        position = index.get(key)
        if position is None or position >= len(metrics):
            return None
        return _num(metrics[position])

    samples = []
    for row in details.get("activityDetailMetrics") or []:
        metrics = row.get("metrics") if isinstance(row, dict) else None
        if not isinstance(metrics, list):
            continue
        distance = pick(metrics, "sumDistance")
        duration = pick(metrics, "sumDuration")
        if distance is None or duration is None:
            continue
        cadence = pick(metrics, "directDoubleCadence")
        if cadence is None:
            single = pick(metrics, "directRunCadence")
            cadence = single * 2 if single is not None else None
        samples.append((distance, duration, pick(metrics, "directHeartRate"), cadence, pick(metrics, "directElevation")))
    samples.sort(key=lambda sample: (sample[1], sample[0]))
    if len(samples) < 2:
        return []

    splits: list[dict[str, Any]] = []
    seg_start_d, seg_start_t = samples[0][0], samples[0][1]
    boundary = (math.floor(seg_start_d / split_m) + 1) * split_m
    hr_sum = cad_sum = weight_hr = weight_cad = 0.0
    hr_max: float | None = None
    gain = loss = 0.0
    last_elev = samples[0][4]

    def close(end_d: float, end_t: float) -> None:
        nonlocal hr_sum, cad_sum, weight_hr, weight_cad, hr_max, gain, loss
        distance = end_d - seg_start_d
        seconds = end_t - seg_start_t
        splits.append(
            {
                "km": len(splits) + 1,
                "distanceM": int(round(distance)),
                "time": clock(seconds),
                "pace": pace(distance / seconds) if seconds > 0 else None,
                "avgHr": int(round(hr_sum / weight_hr)) if weight_hr else None,
                "maxHr": int(round(hr_max)) if hr_max is not None else None,
                "cadence": int(round(cad_sum / weight_cad)) if weight_cad else None,
                "elevGain": int(round(gain)),
                "elevLoss": int(round(loss)),
            }
        )
        hr_sum = cad_sum = weight_hr = weight_cad = 0.0
        hr_max = None
        gain = loss = 0.0

    previous = samples[0]
    for sample in samples[1:]:
        distance, duration, hr, cadence, elevation = sample
        dt = max(duration - previous[1], 0.0)
        while distance >= boundary > previous[0]:
            span = distance - previous[0]
            fraction = (boundary - previous[0]) / span if span > 0 else 1.0
            cross_t = previous[1] + fraction * (duration - previous[1])
            close(boundary, cross_t)
            seg_start_d, seg_start_t = boundary, cross_t
            boundary += split_m
        if hr is not None and hr > 0:
            hr_sum += hr * dt
            weight_hr += dt
            hr_max = hr if hr_max is None else max(hr_max, hr)
        if cadence is not None and cadence > 0:
            cad_sum += cadence * dt
            weight_cad += dt
        if elevation is not None:
            if last_elev is None:
                last_elev = elevation
            else:
                change = elevation - last_elev
                if abs(change) >= elev_hysteresis_m:
                    if change > 0:
                        gain += change
                    else:
                        loss -= change
                    last_elev = elevation
        previous = sample
    if previous[0] - seg_start_d >= min_last_m:
        close(previous[0], previous[1])
    return splits


def hr_band_running_economy(
    details: Any, hr_min: float = 130, hr_max: float = 140, min_seconds: float = 180,
) -> dict[str, Any] | None:
    """Aggregate pace at a fixed heart-rate band from activity detail samples."""
    if not isinstance(details, dict) or hr_min <= 0 or hr_max < hr_min:
        return None
    index = _metric_index(details)
    if not {"sumDistance", "sumDuration", "directHeartRate"}.issubset(index):
        return None
    samples = []
    for row in details.get("activityDetailMetrics") or []:
        metrics = row.get("metrics") if isinstance(row, dict) else None
        if not isinstance(metrics, list):
            continue
        positions = (index["sumDistance"], index["sumDuration"], index["directHeartRate"])
        if any(position >= len(metrics) for position in positions):
            continue
        distance, duration, hr = (_num(metrics[position]) for position in positions)
        if distance is None or duration is None or hr is None or hr <= 0:
            continue
        samples.append((distance, duration, hr))
    samples.sort(key=lambda item: item[1])
    distance_total = seconds_total = hr_seconds = 0.0
    for previous, current in zip(samples, samples[1:]):
        distance = current[0] - previous[0]
        seconds = current[1] - previous[1]
        average_hr = (current[2] + previous[2]) / 2
        if distance > 0 and seconds > 0 and hr_min <= average_hr <= hr_max:
            distance_total += distance
            seconds_total += seconds
            hr_seconds += average_hr * seconds
    if seconds_total < min_seconds or distance_total < 300:
        return None
    pace_seconds = seconds_total / (distance_total / 1000)
    return {
        "hrMin": hr_min,
        "hrMax": hr_max,
        "averageHr": round(hr_seconds / seconds_total),
        "distanceM": round(distance_total),
        "seconds": round(seconds_total),
        "paceSecondsPerKm": round(pace_seconds, 1),
        "pace": pace(1000 / pace_seconds),
    }


def running_technique_metrics(details: Any) -> dict[str, Any] | None:
    """Average Epix running-dynamics metrics without retaining raw samples."""
    if not isinstance(details, dict):
        return None
    index = _metric_index(details)
    if not index:
        return None
    totals: dict[str, list[float]] = {
        "cadence": [],
        "strideCm": [],
        "groundContactMs": [],
        "verticalOscillationCm": [],
    }
    for row in details.get("activityDetailMetrics") or []:
        metrics = row.get("metrics") if isinstance(row, dict) else None
        if not isinstance(metrics, list):
            continue
        def pick(*keys: str) -> float | None:
            for key in keys:
                position = index.get(key)
                if position is not None and position < len(metrics):
                    value = _num(metrics[position])
                    if value is not None:
                        return value
            return None
        cadence = pick("directDoubleCadence")
        if cadence is None:
            single = pick("directRunCadence")
            cadence = single * 2 if single else None
        for name, value in (
            ("cadence", cadence),
            ("strideCm", pick("directStrideLength", "directStrideLengthCm")),
            ("groundContactMs", pick("directGroundContactTime")),
            ("verticalOscillationCm", pick("directVerticalOscillation")),
        ):
            if value is not None and value > 0:
                totals[name].append(value)
    result = {
        name: round(sum(values) / len(values), 1) if values else None
        for name, values in totals.items()
    }
    return result if any(value is not None for value in result.values()) else None


# --- Personal records -----------------------------------------------------

YARD_M = 0.9144
MILE_M = 1609.344

# Garmin personal-record typeIds. kind: time (seconds), distance (m), elevation (m), power (W).
PR_TYPES: dict[int, dict[str, Any]] = {
    1: {"sport": "run", "key": "1k", "label": "1 km", "kind": "time", "meters": 1000},
    2: {"sport": "run", "key": "1mi", "label": "1 mile", "kind": "time", "meters": MILE_M},
    3: {"sport": "run", "key": "5k", "label": "5 km", "kind": "time", "meters": 5000},
    4: {"sport": "run", "key": "10k", "label": "10 km", "kind": "time", "meters": 10000},
    5: {"sport": "run", "key": "half", "label": "Halvmaraton", "kind": "time", "meters": 21097.5},
    6: {"sport": "run", "key": "marathon", "label": "Maraton", "kind": "time", "meters": 42195},
    7: {"sport": "run", "key": "longest", "label": "Længste løb", "kind": "distance"},
    8: {"sport": "ride", "key": "longest", "label": "Længste tur", "kind": "distance"},
    9: {"sport": "ride", "key": "elevation", "label": "Mest højdemeter", "kind": "elevation"},
    10: {"sport": "ride", "key": "power20", "label": "Bedste 20 min effekt", "kind": "power"},
    11: {"sport": "ride", "key": "40k", "label": "Hurtigste 40 km", "kind": "time", "meters": 40000},
    17: {"sport": "swim", "key": "longest", "label": "Længste svømmetur", "kind": "distance"},
    18: {"sport": "swim", "key": "100m", "label": "100 m", "kind": "time", "meters": 100},
    19: {"sport": "swim", "key": "100yd", "label": "100 yd", "kind": "time", "meters": 100 * YARD_M},
    20: {"sport": "swim", "key": "400m", "label": "400 m", "kind": "time", "meters": 400},
    21: {"sport": "swim", "key": "500yd", "label": "500 yd", "kind": "time", "meters": 500 * YARD_M},
    22: {"sport": "swim", "key": "750m", "label": "750 m", "kind": "time", "meters": 750},
    23: {"sport": "swim", "key": "1000m", "label": "1000 m", "kind": "time", "meters": 1000},
    24: {"sport": "swim", "key": "1000yd", "label": "1000 yd", "kind": "time", "meters": 1000 * YARD_M},
    25: {"sport": "swim", "key": "1500m", "label": "1500 m", "kind": "time", "meters": 1500},
    26: {"sport": "swim", "key": "1650yd", "label": "1650 yd", "kind": "time", "meters": 1650 * YARD_M},
}


def activity_url(activity_id: Any) -> str | None:
    if isinstance(activity_id, bool) or not isinstance(activity_id, int) or activity_id <= 0:
        return None
    return f"https://connect.garmin.com/modern/activity/{activity_id}"


def format_record_value(kind: str, value: float) -> str:
    if kind == "time":
        return clock(value) or "–"
    if kind == "distance":
        return f"{value / 1000:.2f} km"
    if kind == "elevation":
        return f"{round(value)} m"
    if kind == "power":
        return f"{round(value)} W"
    return str(value)


def record_rate(sport: str, kind: str, meters: float | None, seconds: float | None) -> dict[str, Any] | None:
    """Pace for runs (s/km), speed for rides (km/h), pace per 100 m for swims."""
    if not meters or not seconds or meters <= 0 or seconds <= 0:
        return None
    if sport == "run":
        value = seconds / (meters / 1000)
        return {"unit": "min/km", "value": round(value, 1), "display": f"{clock(value)} /km"}
    if sport == "ride":
        value = meters / 1000 / (seconds / 3600)
        return {"unit": "km/h", "value": round(value, 1), "display": f"{value:.1f} km/t".replace(".", ",")}
    if sport == "swim":
        value = seconds / (meters / 100)
        return {"unit": "/100 m", "value": round(value, 1), "display": f"{clock(value)} /100 m"}
    return None


def compact_personal_records(records: Any) -> list[dict[str, Any]]:
    """Garmin's official PRs with names, formatted values and activity links."""
    rows = []
    for record in records or []:
        if not isinstance(record, dict):
            continue
        meta = PR_TYPES.get(record.get("typeId"))
        value = _num(record.get("value"))
        if meta is None or value is None or value <= 0:
            continue
        activity_id = record.get("activityId") if isinstance(record.get("activityId"), int) else None
        start = record.get("activityStartDateTimeLocalFormatted") or local_from_shifted_ms(
            record.get("activityStartDateTimeLocal")
        )
        seconds = value if meta["kind"] == "time" else None
        rate = record_rate(meta["sport"], "time", meta.get("meters"), seconds) if seconds else None
        rows.append(
            {
                "typeId": record.get("typeId"),
                "sport": meta["sport"],
                "key": meta["key"],
                "label": meta["label"],
                "kind": meta["kind"],
                "value": round(value, 1),
                "display": format_record_value(meta["kind"], value),
                "rate": rate,
                "date": start[:10] if isinstance(start, str) else None,
                "activityId": activity_id or None,
                "activityName": record.get("activityName"),
                "activityType": record.get("activityType"),
                "url": activity_url(activity_id),
                "source": "garmin",
            }
        )
    rows.sort(key=lambda row: row["typeId"])
    return rows


# --- Record overrides -------------------------------------------------------

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_OVERRIDES_PATH = PROJECT_DIR / "record_overrides.json"
_PR_KEYS = {(meta["sport"], meta["key"]): (type_id, meta) for type_id, meta in PR_TYPES.items()}


def parse_record_value(kind: str, value: Any) -> float | None:
    """Parse '3:10', '1:25:41', '43.14 km', '2130 m', '398 W' or a plain number."""
    number = _num(value)
    if number is not None:
        return number if number > 0 else None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip().lower().replace(",", ".")
    if kind == "time" and ":" in text:
        try:
            parts = [float(part) for part in text.split(":")]
        except ValueError:
            return None
        seconds = 0.0
        for part in parts:
            seconds = seconds * 60 + part
        return seconds if seconds > 0 else None
    match = re.match(r"^([0-9]+(?:\.[0-9]+)?)\s*(km|m|w|s)?$", text)
    if not match:
        return None
    amount = float(match.group(1))
    if match.group(2) == "km":
        amount *= 1000
    return amount if amount > 0 else None


# Built-in corrections that must hold even without a record_overrides.json (e.g. on Render).
# Garmin's 1 km PR of 2:39 (24 Nov 2024, activity 17611460241) was a GPS error.
BUILTIN_RECORD_OVERRIDES: dict[str, Any] = {
    "run": {
        "1k": {
            "exclude_activity_ids": [17611460241],
            "value": "3:10",
            "date": "2026-09-17",
            "activity_id": 24395996608,
            "activity_name": "Byløb",
            "note": "Garmin 2:39 (24. nov 2024) var GPS-fejl",
        }
    }
}


def load_record_overrides(path: str | Path | None = None) -> dict[str, Any]:
    """Built-in corrections, overlaid by record_overrides.json (RECORD_OVERRIDES env, else the project folder)."""
    merged: dict[str, Any] = json.loads(json.dumps(BUILTIN_RECORD_OVERRIDES))
    chosen = Path(path) if path else Path(os.getenv("RECORD_OVERRIDES") or DEFAULT_OVERRIDES_PATH).expanduser()
    try:
        data = json.loads(chosen.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        data = {}
    if isinstance(data, dict):
        for sport, entries in data.items():
            if isinstance(entries, dict) and isinstance(merged.get(sport), dict):
                merged[sport].update(entries)
            else:
                merged[sport] = entries
    return merged


def excluded_activity_ids(overrides: Any) -> set[int]:
    ids: set[int] = set()
    for sport in (overrides or {}).values():
        if not isinstance(sport, dict):
            continue
        for entry in sport.values():
            if isinstance(entry, dict):
                ids.update(item for item in entry.get("exclude_activity_ids") or [] if isinstance(item, int))
    return ids


def apply_record_overrides(rows: list[dict[str, Any]], overrides: Any) -> list[dict[str, Any]]:
    """Replace or drop Garmin PRs according to the overrides file. Overridden rows are flagged."""
    result = [dict(row) for row in rows]
    for sport, entries in (overrides or {}).items():
        if not isinstance(entries, dict):
            continue
        for key, entry in entries.items():
            if not isinstance(entry, dict) or (sport, key) not in _PR_KEYS:
                continue
            type_id, meta = _PR_KEYS[(sport, key)]
            excluded = {item for item in entry.get("exclude_activity_ids") or [] if isinstance(item, int)}
            current = next((row for row in result if row["sport"] == sport and row["key"] == key), None)
            value = parse_record_value(meta["kind"], entry.get("value"))
            if value is None:
                if current and current.get("activityId") in excluded:
                    result.remove(current)
                continue
            activity_id = entry.get("activity_id") if isinstance(entry.get("activity_id"), int) else None
            seconds = value if meta["kind"] == "time" else None
            replacement = {
                "typeId": type_id,
                "sport": sport,
                "key": key,
                "label": meta["label"],
                "kind": meta["kind"],
                "value": round(value, 1),
                "display": format_record_value(meta["kind"], value),
                "rate": record_rate(sport, "time", meta.get("meters"), seconds) if seconds else None,
                "date": entry.get("date"),
                "activityId": activity_id,
                "activityName": entry.get("activity_name"),
                "activityType": None,
                "url": activity_url(activity_id),
                "source": "override",
                "overridden": True,
                "note": entry.get("note"),
                "garminValue": current.get("value") if current else None,
                "garminDisplay": current.get("display") if current else None,
                "garminDate": current.get("date") if current else None,
            }
            if current:
                result[result.index(current)] = replacement
            else:
                result.append(replacement)
    result.sort(key=lambda row: row["typeId"])
    return result
