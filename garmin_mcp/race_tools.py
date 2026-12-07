"""Race forecasts with a confidence %, aerobic trend and race-day fuel plans.

Pure functions on data the dashboard payload already has (runYear list, Garmin race predictor,
VO2max, weight), so they are recomputed at every hourly refresh. No network calls here.
"""

from __future__ import annotations

import math
from datetime import date, timedelta
from typing import Any

MARATHON_M = 42195
DISTANCE_M = {"5k": 5000, "10k": 10000, "half": 21097.5, "marathon": MARATHON_M}
SPLIT_KEYS = {"5000": 5000, "10000": 10000, "21098": 21097.5, "42195": MARATHON_M}
QUALITY_TE = {"TEMPO", "LACTATE_THRESHOLD", "THRESHOLD", "VO2MAX", "ANAEROBIC_CAPACITY", "SPEED"}
EFFORT_DAYS = 42
RIEGEL = 1.06

# Weight: Garmin has no weigh-ins, so these are settings. Every kg above race weight costs ~1 %
# of race time (common rule of thumb) and lowers the confidence.
import os as _os
# TILPAS: saet CURRENT_WEIGHT_KG og RACE_WEIGHT_KG som miljoevariabler (se README).
CURRENT_WEIGHT_KG = float(_os.getenv("CURRENT_WEIGHT_KG", "70"))
RACE_WEIGHT_KG = float(_os.getenv("RACE_WEIGHT_KG", "70"))
WEIGHT_TIME_PER_KG = 0.01


def _num(value: Any) -> float:
    try:
        out = float(value)
    except (TypeError, ValueError):
        return 0.0
    return out if math.isfinite(out) else 0.0


def _clock(seconds: float) -> str:
    seconds = int(round(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes, secs = divmod(rest, 60)
    return f"{hours}:{minutes:02d}:{secs:02d}" if hours else f"{minutes}:{secs:02d}"


def daniels_time(vo2: float, meters: float) -> float | None:
    """Race time (s) for a VDOT/VO2max via the Daniels/Gilbert formula (bisection on minutes)."""
    if vo2 <= 20:
        return None

    def vdot_of(minutes: float) -> float:
        speed = meters / minutes
        cost = -4.60 + 0.182258 * speed + 0.000104 * speed * speed
        share = 0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)
        return cost / share

    low, high = meters / 1000 * 2.0, meters / 1000 * 8.0
    for _ in range(60):
        middle = (low + high) / 2
        low, high = (low, middle) if vdot_of(middle) < vo2 else (middle, high)
    return round((low + high) / 2 * 60, 1)


def _runs(run_year: Any) -> list[dict[str, Any]]:
    rows = (run_year or {}).get("list") if isinstance(run_year, dict) else None
    return [row for row in rows or [] if isinstance(row, dict) and isinstance(row.get("date"), str)]


def weekly_km(run_year: Any, today: date, weeks: int = 6) -> float | None:
    """Average running km in the last `weeks` full weeks (the current week is skipped)."""
    rows = (run_year or {}).get("weeks") if isinstance(run_year, dict) else None
    monday = (today - timedelta(days=today.weekday())).isoformat()
    full = [row for row in rows or [] if isinstance(row, dict) and row.get("from", "") < monday]
    full = full[-weeks:]
    if not full:
        return None
    return round(sum(_num(row.get("km")) for row in full) / len(full), 1)


INTERVAL_DAYS = 28
INTERVAL_TE = {"VO2MAX", "ANAEROBIC_CAPACITY", "SPEED", "LACTATE_THRESHOLD", "THRESHOLD", "TEMPO"}
INTERVAL_WEIGHT = 0.25


def interval_factor(rep_m: float) -> float:
    """5 km race pace = average rep pace x factor.

    Short reps with jog recovery run near mile/3 km pace (Daniels R/I pace), clearly faster than
    5 km pace. Daniels: R pace is ~6 s/400 m faster than I pace, and I pace is roughly 3-5 km pace,
    which puts 400 m reps at about 6-8 % faster than 5 km pace. We choose the conservative end so
    intervals never overpredict: 400 m reps x1.07, 600-1000 m x1.04, longer reps x1.02.
    """
    if rep_m <= 500:
        return 1.07
    if rep_m <= 1100:
        return 1.04
    return 1.02


def work_reps(laps: Any) -> list[dict[str, float]]:
    """Work reps from Garmin laps (same rules as the 'Ramte målet?' table in the app)."""
    rows = [lap for lap in laps or [] if isinstance(lap, dict)
            and _num(lap.get("distanceM")) > 0 and _num(lap.get("paceSecondsPerKm")) > 0]
    typed = any(lap.get("type") in ("ACTIVE", "INTERVAL") for lap in rows)
    cand = [lap for lap in rows if not typed or lap.get("type") in ("ACTIVE", "INTERVAL")]
    cand = [lap for lap in cand if 150 <= _num(lap.get("distanceM")) <= 3000]
    if not typed and cand:
        paces = sorted(_num(lap.get("paceSecondsPerKm")) for lap in cand)
        cut = (paces[0] + paces[-1]) / 2
        cand = [lap for lap in cand if _num(lap.get("paceSecondsPerKm")) < cut]
    if len(cand) < 3:
        return []
    dists = sorted(_num(lap.get("distanceM")) for lap in cand)
    mid = dists[len(dists) // 2]
    return [{"distanceM": _num(lap.get("distanceM")), "paceS": _num(lap.get("paceSecondsPerKm"))}
            for lap in cand if mid * 0.75 <= _num(lap.get("distanceM")) <= mid * 1.3]


def is_interval_run(row: dict[str, Any]) -> bool:
    name = str(row.get("name") or "").lower()
    return (str(row.get("te") or "").upper() in INTERVAL_TE
            or any(word in name for word in ("interval", "x400", "x 400", "×", "gentag", "rep", "fartlek")))


def interval_estimate(run_year: Any, today: date) -> tuple[str, float, int] | None:
    """Best 5 km estimate (date, seconds, reps) from interval sessions in the last 28 days."""
    first = (today - timedelta(days=INTERVAL_DAYS)).isoformat()
    best = None
    for row in _runs(run_year):
        if not (first <= row["date"] <= today.isoformat()) or not row.get("reps"):
            continue
        reps = work_reps(row["reps"]) if "paceSecondsPerKm" in (row["reps"][0] or {}) else row["reps"]
        reps = [rep for rep in reps if _num(rep.get("paceS")) > 0 and _num(rep.get("distanceM")) > 0]
        if len(reps) < 4:
            continue
        total_m = sum(_num(rep["distanceM"]) for rep in reps)
        avg_pace = sum(_num(rep["paceS"]) * _num(rep["distanceM"]) for rep in reps) / total_m
        rep_m = total_m / len(reps)
        seconds = avg_pace * interval_factor(rep_m) * 5
        if best is None or seconds < best[1]:
            best = (row["date"], seconds, len(reps))
    return best


def race_forecast(
    key: str,
    today: date,
    run_year: Any,
    garmin_seconds: float | None = None,
    vo2: float | None = None,
    weight_now: float | None = None,
    race_weight: float | None = None,
    goal_seconds: float | None = None,
) -> dict[str, Any] | None:
    """Time interval + confidence % for a distance from Garmin's predictor, VDOT and recent hard efforts.

    Confidence rises with recent quality sessions and fresh fast efforts, and falls when the
    estimates disagree, data is old, marathon volume or long runs are low, or weight is above race weight.
    """
    meters = DISTANCE_M[key]
    marathon = key == "marathon"
    first = (today - timedelta(days=EFFORT_DAYS)).isoformat()
    recent = [row for row in _runs(run_year) if first <= row["date"] <= today.isoformat()]
    efforts = []
    for row in recent:
        for split, split_m in SPLIT_KEYS.items():
            seconds = _num((row.get("splits") or {}).get(split))
            if seconds > 0 and split_m >= 5000:
                # Training splits are not all-out; a rested race is ~2 % faster.
                efforts.append((row["date"], seconds * (meters / split_m) ** RIEGEL * 0.98))
    estimates: list[tuple[str, float, float]] = []
    if garmin_seconds and garmin_seconds > 0:
        estimates.append(("garmin", float(garmin_seconds), 0.35))
    vdot = daniels_time(_num(vo2), meters) if vo2 else None
    if vdot:
        estimates.append(("vdot", vdot, 0.2))
    if efforts:
        estimates.append(("indsats", min(seconds for _day, seconds in efforts), 0.45))
    interval = None if marathon else interval_estimate(run_year, today)
    if interval:
        # Scale the 5 km estimate to other short distances with Riegel.
        estimates.append(("intervaller", interval[1] * (meters / 5000) ** RIEGEL, INTERVAL_WEIGHT))
    if not estimates:
        return None
    volume = weekly_km(run_year, today)
    long_runs = [row for row in recent if _num(row.get("km")) >= 25]
    volume_penalty = 0.0
    if marathon:
        # Fast short efforts overestimate the marathon unless volume is there (~70+ km/week).
        volume_penalty = max(0.0, (70 - (volume or 0)) / 70) * 0.05 + (0.0 if long_runs else 0.015)
    extra_kg = max(0.0, (weight_now or 0) - (race_weight or 0)) if weight_now and race_weight else 0.0
    weight_factor = 1 + extra_kg * WEIGHT_TIME_PER_KG
    adjusted = [(name, seconds * (1 + (volume_penalty if name != "garmin" else volume_penalty / 2)) * weight_factor, weight)
                for name, seconds, weight in estimates]
    total = sum(weight for _name, _seconds, weight in adjusted)
    center = sum(seconds * weight for _name, seconds, weight in adjusted) / total
    spread = (max(s for _n, s, _w in adjusted) - min(s for _n, s, _w in adjusted)) / center

    quality = [row for row in recent if str(row.get("te") or "").upper() in QUALITY_TE
               and row["date"] >= (today - timedelta(days=28)).isoformat()]
    confidence = 45 + min(24, 6 * len(quality))
    newest = max((day for day, _seconds in efforts), default=None)
    if newest:
        age = (today - date.fromisoformat(newest)).days
        confidence += 10 if age <= 14 else 5
    else:
        confidence -= 10
    reasons = []
    if interval:
        others = [seconds for name, seconds, _w in adjusted if name != "intervaller"]
        own = next(seconds for name, seconds, _w in adjusted if name == "intervaller")
        if others:
            mean_other = sum(others) / len(others)
            gap = (mean_other - own) / mean_other
            if abs(gap) <= 0.03:
                confidence += 5
            if gap > 0.03:
                reasons.append(f"intervallerne peger {gap * 100:.0f} % hurtigere end resten, vægtet lavt")
        # Intervals are weighted low, so do not let their gap eat confidence.
        rest = [seconds for name, seconds, _w in adjusted if name != "intervaller"] or [center]
        spread = (max(rest) - min(rest)) / center
    confidence -= min(20, spread * 100 * 2)
    if len(estimates) < 2:
        confidence -= 10
    if marathon:
        if not long_runs:
            confidence -= 10
            reasons.append("ingen ture over 25 km de sidste 6 uger")
        if volume is not None and volume < 60:
            confidence -= 5
            reasons.append(f"{round(volume)} km om ugen i snit")
    if weight_now and race_weight and weight_now > race_weight + 0.5:
        confidence -= min(10, (weight_now - race_weight) * 3)
        reasons.append(f"{weight_now - race_weight:.0f} kg over løbsvægt")
    confidence = int(max(30, min(85, round(confidence / 5) * 5)))
    half = center * ((0.008 if marathon else 0.006) + (100 - confidence) / 100 * (0.03 if marathon else 0.02)) + center * spread * 0.15
    low, high = center - half, center + half
    step = 60 if marathon else 1
    low, high = math.floor(low / step) * step, math.ceil(high / step) * step
    if marathon:
        text = f"{_clock(low)[:-3]}–{_clock(high)[:-3]}"
    else:
        text = f"{_clock(low)}–{_clock(high)}"
    return {
        "distance": key,
        "seconds": round(center),
        "low": int(low),
        "high": int(high),
        "confidence": confidence,
        "text": f"{text}, {confidence} %",
        "range": text,
        "onTrack": bool(goal_seconds and high <= goal_seconds),
        "parts": {name: round(seconds) for name, seconds, _w in adjusted},
        "qualitySessions": len(quality),
        "weeklyKm": volume,
        "longRuns": len(long_runs),
        "notes": reasons,
        "intervalSession": {"date": interval[0], "reps": interval[2]} if interval else None,
        "weightKg": weight_now,
        "raceWeightKg": race_weight,
    }


def aerobic_trend(run_year: Any, today: date, reference_hr: int = int(_os.getenv("EASY_REFERENCE_HR", "150"))) -> dict[str, Any]:
    """Pace at the same heart rate (reference_hr) on easy/steady runs, one point per month in this year.

    Pace is scaled to the reference heart rate (pace × HR / reference), which works well inside the
    easy band. Only runs of 5+ km with average HR 125–155 that are not races or hard sessions count.
    """
    year = str(today.year)
    months: dict[str, list[tuple[float, float]]] = {}
    for row in _runs(run_year):
        hr, pace, km = _num(row.get("hr")), _num(row.get("pace")), _num(row.get("km"))
        if not row["date"].startswith(year) or row.get("race") or km < 5 or not 140 <= hr <= 160 or pace <= 0:
            continue
        if str(row.get("te") or "").upper() in QUALITY_TE - {"TEMPO"}:
            continue
        months.setdefault(row["date"][:7], []).append((pace * hr / reference_hr, km))
    series = []
    for month in sorted(months):
        values = months[month]
        weight = sum(km for _pace, km in values)
        series.append({"date": month + "-15", "month": month, "pace": round(sum(p * km for p, km in values) / weight, 1),
                       "runs": len(values)})
    out: dict[str, Any] = {"referenceHr": reference_hr, "series": series, "headline": None, "detail": None}
    if len(series) >= 2:
        first, last = series[0], series[-1]
        diff = round(first["pace"] - last["pace"])
        names = ("januar", "februar", "marts", "april", "maj", "juni", "juli", "august", "september",
                 "oktober", "november", "december")
        since = names[int(first["month"][5:]) - 1]
        out["change"] = diff
        if diff >= 3:
            out["headline"] = "Du løber hurtigere på samme puls"
            out["detail"] = (f"{diff} sek. hurtigere pr. km ved {reference_hr} i puls end i {since}. "
                             "Hjertet skal arbejde mindre for samme fart – din grundform vokser.")
        elif diff <= -3:
            out["headline"] = "Lidt langsommere på samme puls lige nu"
            out["detail"] = (f"{-diff} sek. langsommere pr. km ved {reference_hr} i puls end i {since}. "
                             "Det sker tit efter hårde uger, varme eller træthed – rolige ture bygger det op igen.")
        else:
            out["headline"] = "Samme fart på samme puls"
            out["detail"] = f"Stabilt siden {since}. Flere rolige kilometer får kurven til at falde."
    return out


def fuel_plan(key: str, race_seconds: float) -> dict[str, Any]:
    """Race-day carbs (g/km) and fluid (ml/km) from mainstream guidance; practise in training."""
    meters = DISTANCE_M[key]
    km = meters / 1000
    hours = race_seconds / 3600
    if key == "5k":
        return {"distance": key, "carbsPerKm": 0, "fluidPerKm": 0, "carbsTotal": 0, "fluidTotal": 0,
                "lines": ["Intet under løbet – 17 minutter er for kort til, at det hjælper.",
                          "Morgenmad 2–3 timer før og et par slurke vand i opvarmningen."]}
    carbs_per_hour, fluid_per_hour = 75, 500   # 60–90 g/h and 400–800 ml/h for a fast marathon.
    carbs_km = carbs_per_hour * hours / km
    fluid_km = fluid_per_hour * hours / km
    total = carbs_per_hour * hours
    gels = round(total / 25)
    every = round(km / max(1, gels))
    return {
        "distance": key,
        "carbsPerHour": carbs_per_hour,
        "fluidPerHour": fluid_per_hour,
        "carbsPerKm": round(carbs_km, 1),
        "fluidPerKm": round(fluid_km),
        "carbsTotal": round(total),
        "fluidTotal": round(fluid_per_hour * hours / 50) * 50,
        "lines": [
            f"Ca. {round(carbs_km)} g kulhydrat pr. km (75 g i timen) – fx en gel á 25 g hver {every}. km, første ved 5 km.",
            f"Ca. {round(fluid_km)} ml væske pr. km (ca. 500 ml i timen) – et par slurke ved hver væskedepot.",
            "Øv det på langturene, så maven kender mængden på løbsdagen.",
        ],
    }


def summary(payload: dict[str, Any], races_raw: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """All four features for the dashboard payload."""
    try:
        today = date.fromisoformat(str(payload.get("date")))
    except ValueError:
        today = date.today()
    run_year = payload.get("runYear")
    predictions = payload.get("garminPredictions") or {}
    vo2 = None
    for activity in payload.get("activities") or []:
        if activity.get("sport") == "run" and _num(activity.get("vo2")) > 0:
            vo2 = _num(activity.get("vo2"))
            break
    weights = payload.get("weight") or []
    weight_now = _num(weights[-1].get("value")) if weights else CURRENT_WEIGHT_KG
    race_weight = RACE_WEIGHT_KG
    forecasts = {
        "5k": race_forecast("5k", today, run_year, predictions.get("5k"), vo2, weight_now, race_weight, int(_os.getenv("GOAL_5K_SECONDS", "1200"))),
        "marathon": race_forecast("marathon", today, run_year, predictions.get("marathon"), vo2, weight_now,
                                  race_weight, int(_os.getenv("GOAL_MARATHON_SECONDS", "12600"))),
    }
    return {
        "forecasts": forecasts,
        "aerobicTrend": aerobic_trend(run_year, today),
        "fuel": {"marathon": fuel_plan("marathon", int(_os.getenv("GOAL_MARATHON_SECONDS", str(3 * 3600 + 30 * 60)))), "5k": fuel_plan("5k", int(_os.getenv("GOAL_5K_SECONDS", "1200")))},
    }
