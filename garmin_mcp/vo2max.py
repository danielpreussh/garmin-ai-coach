"""VO2max history, trends and a simple 'what makes it rise' analysis.

Pure functions: inputs are Garmin max-metrics rows and normalized activities
(dashboard_data.normalize_activity); output is plain JSON for the dashboard.
"""
from __future__ import annotations

import math
from datetime import date, timedelta
from statistics import mean, median
from typing import Any

GOAL_VO2MAX = 60.0
LONG_RUN_KM = 16.0
LONG_RIDE_S = 2.5 * 3600
HARD_AEROBIC = 3.5
HARD_ANAEROBIC = 2.0
WINDOW_WEEKS = 3
PHASE_THRESHOLD = 1.0
KEY_EVENTS = [
    {"date": "2026-05-10", "label": "Marathon 2026", "kind": "marathon"},
    {"date": "2026-08-16", "label": "Ironman 2026", "kind": "ironman"},
]
FACTORS = {
    "runKm": "løb km/uge",
    "hard": "hårde pas/uge",
    "z45": "min i zone 4–5/uge",
    "longKm": "langtur-km/uge",
    "rideH": "cykeltimer/uge",
}


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value <= 0:
        return None
    return float(value)


def parse_maxmet(rows: Any) -> dict[str, list[dict[str, Any]]]:
    """Garmin /maxmet/daily rows -> {"run": [{date, value}], "cycling": [...]}, sorted, one value per day."""
    out: dict[str, dict[str, float]] = {"run": {}, "cycling": {}}
    for row in rows if isinstance(rows, list) else []:
        if not isinstance(row, dict):
            continue
        for key, sport in (("generic", "run"), ("cycling", "cycling")):
            item = row.get(key)
            if not isinstance(item, dict) or not isinstance(item.get("calendarDate"), str):
                continue
            value = _num(item.get("vo2MaxPreciseValue")) or _num(item.get("vo2MaxValue"))
            if value:
                out[sport][item["calendarDate"][:10]] = round(value, 1)
    return {sport: [{"date": day, "value": values[day]} for day in sorted(values)] for sport, values in out.items()}


def clean_series(series: list[dict[str, Any]], window: int = 3, tolerance: float = 1.0) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Drop one-off spikes: a value more than `tolerance` away from the median of its `window`
    neighbours on BOTH sides (Garmin occasionally writes e.g. 45 between two 52s). Returns (kept, removed)."""
    kept = list(series)
    removed: list[dict[str, Any]] = []
    for _ in range(2):
        out = []
        for index, row in enumerate(kept):
            left = kept[max(0, index - window):index]
            right = kept[index + 1:index + 1 + window]
            # A spike disagrees with both sides; a real step change agrees with one of them.
            if left and right and len(left) + len(right) >= 3:
                d_left = row["value"] - median(item["value"] for item in left)
                d_right = row["value"] - median(item["value"] for item in right)
                spike = abs(d_left) > tolerance and abs(d_right) > tolerance and (d_left > 0) == (d_right > 0)
            else:
                spike = False
            if spike:
                removed.append(row)
            else:
                out.append(row)
        if len(out) == len(kept):
            break
        kept = out
    return kept, sorted(removed, key=lambda row: row["date"])


def merge_series(old: list[dict[str, Any]], new: list[dict[str, Any]]) -> list[dict[str, Any]]:
    values = {row["date"]: row["value"] for row in old or []}
    values.update({row["date"]: row["value"] for row in new or []})
    return [{"date": day, "value": values[day]} for day in sorted(values)]


def value_on(series: list[dict[str, Any]], day: str) -> dict[str, Any] | None:
    """Latest measurement on or before day."""
    hit = None
    for row in series:
        if row["date"] > day:
            break
        hit = row
    return hit


def trend(series: list[dict[str, Any]], today: date, days: int) -> dict[str, Any] | None:
    if not series:
        return None
    now = value_on(series, today.isoformat())
    then = value_on(series, (today - timedelta(days=days)).isoformat())
    if not now or not then:
        return {"days": days, "delta": None, "from": None, "fromDate": None}
    return {"days": days, "delta": round(now["value"] - then["value"], 1), "from": then["value"], "fromDate": then["date"]}


def peak(series: list[dict[str, Any]]) -> dict[str, Any] | None:
    if not series:
        return None
    best = max(row["value"] for row in series)
    first = next(row for row in series if row["value"] == best)
    return {"value": best, "date": first["date"]}


def daily_rows(run: list[dict[str, Any]], cycling: list[dict[str, Any]], end: date) -> list[dict[str, Any]]:
    """One row per day from the first measurement, forward-filled (Garmin keeps the value until it changes).
    Cycling is only filled between its first and last measurement."""
    starts = [series[0]["date"] for series in (run, cycling) if series]
    if not starts:
        return []
    day = date.fromisoformat(min(starts))
    run_map = {row["date"]: row["value"] for row in run}
    cyc_map = {row["date"]: row["value"] for row in cycling}
    cyc_last = cycling[-1]["date"] if cycling else None
    rows, last_run, last_cyc = [], None, None
    while day <= end:
        iso = day.isoformat()
        last_run = run_map.get(iso, last_run)
        last_cyc = cyc_map.get(iso, last_cyc)
        rows.append({
            "date": iso,
            "run": last_run,
            "cycling": last_cyc if cyc_last and iso <= cyc_last else None,
            "measured": iso in run_map,
        })
        day += timedelta(days=1)
    return rows


def week_start(day: date) -> date:
    return day - timedelta(days=day.weekday())


def is_hard(activity: dict[str, Any]) -> bool:
    """High-intensity session: aerobic TE >= 3.5 or anaerobic TE >= 2.0, long runs/rides excluded (they count as volume)."""
    if activity.get("sport") not in {"run", "ride"}:
        return False
    if activity["sport"] == "run" and (activity.get("distance") or 0) >= LONG_RUN_KM * 1000:
        return False
    if activity["sport"] == "ride" and (activity.get("moving") or activity.get("duration") or 0) >= LONG_RIDE_S:
        return False
    return (activity.get("aerobic") or 0) >= HARD_AEROBIC or (activity.get("anaerobic") or 0) >= HARD_ANAEROBIC


def weekly_training(activities: list[dict[str, Any]], start: date, end: date) -> list[dict[str, Any]]:
    weeks: dict[str, dict[str, Any]] = {}
    monday = week_start(start)
    while monday <= end:
        weeks[monday.isoformat()] = {"week": monday.isoformat(), "runKm": 0.0, "longKm": 0.0, "longest": 0.0,
                                     "z45": 0.0, "hard": 0, "rideH": 0.0, "runs": 0}
        monday += timedelta(days=7)
    for activity in activities:
        if activity.get("type") == "multi_sport" or not activity.get("date"):
            continue
        key = week_start(date.fromisoformat(activity["date"])).isoformat()
        week = weeks.get(key)
        if week is None:
            continue
        zones = activity.get("hrZones") or []
        if activity.get("sport") in {"run", "ride", "swim"} and len(zones) >= 5:
            week["z45"] += (zones[3] + zones[4]) / 60
        if activity.get("sport") == "run":
            km = (activity.get("distance") or 0) / 1000
            week["runKm"] += km
            week["runs"] += 1
            week["longest"] = max(week["longest"], km)
            if km >= LONG_RUN_KM:
                week["longKm"] += km
        elif activity.get("sport") == "ride":
            week["rideH"] += (activity.get("moving") or activity.get("duration") or 0) / 3600
        if is_hard(activity):
            week["hard"] += 1
    for week in weeks.values():
        for key in ("runKm", "longKm", "longest", "z45", "rideH"):
            week[key] = round(week[key], 1)
    return [weeks[key] for key in sorted(weeks)]


def _avg(weeks: list[dict[str, Any]], key: str) -> float | None:
    return round(mean(week[key] for week in weeks), 1) if weeks else None


def windows(weekly: list[dict[str, Any]], run: list[dict[str, Any]], size: int = WINDOW_WEEKS) -> list[dict[str, Any]]:
    """For each week W: VO2max change from the end of week W-size to the end of W, and the
    average training in the `size` weeks that led up to it (W-size+1 .. W)."""
    out = []
    for index in range(size, len(weekly)):
        end_day = (date.fromisoformat(weekly[index]["week"]) + timedelta(days=6)).isoformat()
        start_day = (date.fromisoformat(weekly[index - size]["week"]) + timedelta(days=6)).isoformat()
        now, before = value_on(run, end_day), value_on(run, start_day)
        if not now or not before or before["date"] < run[0]["date"]:
            continue
        # Skip windows where Garmin produced no new measurement at all (nothing to learn from).
        if not any(start_day < row["date"] <= end_day for row in run):
            continue
        block = weekly[index - size + 1:index + 1]
        row = {"end": end_day, "start": start_day, "delta": round(now["value"] - before["value"], 1), "vo2": now["value"]}
        row.update({key: _avg(block, key) for key in FACTORS})
        out.append(row)
    return out


def pearson(xs: list[float], ys: list[float]) -> float | None:
    if len(xs) < 5:
        return None
    mx, my = mean(xs), mean(ys)
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    if not sx or not sy:
        return None
    return round(sum((x - mx) * (y - my) for x, y in zip(xs, ys)) / (sx * sy), 2)


def phases(run: list[dict[str, Any]], threshold: float = PHASE_THRESHOLD) -> list[dict[str, Any]]:
    """Zig-zag segmentation: a phase ends when the value reverses by at least `threshold`."""
    if len(run) < 2:
        return []
    turns = [run[0]]
    direction = 0
    extreme = run[0]
    for row in run[1:]:
        if direction >= 0 and row["value"] >= extreme["value"]:
            extreme = row if direction == 1 or row["value"] > extreme["value"] else extreme
            if direction == 0 and row["value"] - turns[-1]["value"] >= threshold:
                direction = 1
            continue
        if direction <= 0 and row["value"] <= extreme["value"]:
            extreme = row if direction == -1 or row["value"] < extreme["value"] else extreme
            if direction == 0 and turns[-1]["value"] - row["value"] >= threshold:
                direction = -1
            continue
        if direction == 1 and extreme["value"] - row["value"] >= threshold:
            turns.append(extreme); direction = -1; extreme = row
        elif direction == -1 and row["value"] - extreme["value"] >= threshold:
            turns.append(extreme); direction = 1; extreme = row
        elif direction == 0:
            if row["value"] - turns[-1]["value"] >= threshold:
                direction, extreme = 1, row
            elif turns[-1]["value"] - row["value"] >= threshold:
                direction, extreme = -1, row
    if extreme is not turns[-1]:
        turns.append(extreme)
    if turns[-1]["date"] != run[-1]["date"] and abs(run[-1]["value"] - turns[-1]["value"]) >= 0.3:
        turns.append(run[-1])   # current, still-open phase
    out = []
    for a, b in zip(turns, turns[1:]):
        delta = round(b["value"] - a["value"], 1)
        if abs(delta) < 0.3:
            continue
        days = (date.fromisoformat(b["date"]) - date.fromisoformat(a["date"])).days
        out.append({"start": a["date"], "end": b["date"], "from": a["value"], "to": b["value"], "delta": delta,
                    "weeks": round(days / 7, 1), "direction": "up" if delta > 0 else "down",
                    "ratePerWeek": round(delta / (days / 7), 2) if days else None})
    return out


def phase_training(phase: dict[str, Any], weekly: list[dict[str, Any]]) -> dict[str, Any]:
    start = week_start(date.fromisoformat(phase["start"])).isoformat()
    block = [week for week in weekly if start <= week["week"] <= phase["end"]]
    return {key: _avg(block, key) for key in FACTORS} | {"weeksCounted": len(block)}


def _fmt(value: float | None, digits: int = 1) -> str:
    if value is None:
        return "–"
    text = f"{value:.{digits}f}".replace(".", ",")
    return text[:-2] if digits and text.endswith(",0") else text


def _signed(value: float | None) -> str:
    if value is None:
        return "–"
    value = round(value, 1)
    return ("+" if value > 0 else "−" if value < 0 else "±") + _fmt(abs(value))


def _date_dk(iso: str) -> str:
    months = ["jan", "feb", "mar", "apr", "maj", "jun", "jul", "aug", "sep", "okt", "nov", "dec"]
    day = date.fromisoformat(iso)
    return f"{day.day}. {months[day.month - 1]} {day.year}"


def vdot(meters: float, seconds: float) -> float:
    """Jack Daniels' VDOT for a race result."""
    minutes = seconds / 60
    velocity = meters / minutes
    vo2 = -4.60 + 0.182258 * velocity + 0.000104 * velocity ** 2
    percent = 0.8 + 0.1894393 * math.exp(-0.012778 * minutes) + 0.2989558 * math.exp(-0.1932605 * minutes)
    return vo2 / percent


def time_for_vdot(target: float, meters: float = 5000) -> float:
    lo, hi = 600.0, 3600.0
    for _ in range(60):
        mid = (lo + hi) / 2
        if vdot(meters, mid) > target:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def analysis(run: list[dict[str, Any]], weekly: list[dict[str, Any]], plan: list[dict[str, Any]] | None,
             current: float | None, goal_seconds: float = 1200, since: str | None = None,
             today: date | None = None, events: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    """`since`: first date with HR-zone data; windows and bullets only use data from then on."""
    since = since or "0000-00-00"
    wins = [w for w in windows(weekly, run) if w["start"] >= since]
    ups = [w for w in wins if w["delta"] >= 0.5]
    downs = [w for w in wins if w["delta"] <= -0.5]
    corr = {key: pearson([w[key] for w in wins], [w["delta"] for w in wins]) for key in FACTORS}
    compare = {key: {"up": _avg(ups, key), "down": _avg(downs, key), "all": _avg(wins, key)} for key in FACTORS}
    phase_rows = []
    for phase in phases(run):
        phase_rows.append(phase | phase_training(phase, weekly))
    bullets: list[str] = []
    if ups and downs:
        bullets.append(
            f"I 3-ugers perioder hvor din VO₂max steg (≥ +0,5, n = {len(ups)}) løb du i snit {_fmt(compare['runKm']['up'])} km/uge "
            f"med {_fmt(compare['hard']['up'])} hårde pas og {_fmt(compare['z45']['up'], 0)} min i zone 4–5 pr. uge – "
            f"mod {_fmt(compare['runKm']['down'])} km, {_fmt(compare['hard']['down'])} hårde pas og {_fmt(compare['z45']['down'], 0)} min "
            f"i perioder hvor den faldt (n = {len(downs)})."
        )
    ranked = sorted((key for key in FACTORS if corr[key] is not None), key=lambda key: -abs(corr[key]))
    rule = None
    if wins:
        km_cut = 5 * round(median(w["runKm"] for w in wins) / 5)
        km_cut = max(km_cut, 20)
        both = [w for w in wins if w["hard"] >= 2 and w["runKm"] >= km_cut]
        rest = [w for w in wins if not (w["hard"] >= 2 and w["runKm"] >= km_cut)]
        if both and rest:
            rule = {"kmCut": km_cut, "n": len(both), "nRest": len(rest),
                    "delta": round(mean(w["delta"] for w in both), 2), "deltaRest": round(mean(w["delta"] for w in rest), 2),
                    "upShare": round(sum(w["delta"] > 0 for w in both) / len(both) * 100),
                    "upShareRest": round(sum(w["delta"] > 0 for w in rest) / len(rest) * 100)}
            bullets.append(
                f"3-ugers blokke med ≥ 2 hårde pas/uge og ≥ {km_cut} km løb/uge (n = {rule['n']}) gav i snit {_signed(rule['delta'])} "
                f"i VO₂max, og {rule['upShare']} % af dem endte med en stigning – mod {_signed(rule['deltaRest'])} og {rule['upShareRest']} % "
                f"for alle andre blokke (n = {rule['nRest']})."
            )
    if ranked:
        top = ranked[0]
        strength = "svage til moderate" if abs(corr[top]) < 0.5 else "moderate til stærke"
        bullets.append(
            f"Af de målte faktorer hænger {FACTORS[top]} tættest sammen med ændringen over 3 uger (r = {_fmt(corr[top], 2)}); "
            + ", ".join(f"{FACTORS[key]} r = {_fmt(corr[key], 2)}" for key in ranked[1:])
            + f". Alle er {strength} sammenhænge – det er summen af volumen og intensitet, der flytter tallet."
        )
    rises = sorted((p for p in phase_rows if p["direction"] == "up" and p["weeks"] >= 2 and p["start"] >= since), key=lambda p: -p["delta"])[:3]
    if rises:
        bullets.append(
            "Dine største stigninger: " + "; ".join(
                f"{_date_dk(p['start'])}–{_date_dk(p['end'])} {_signed(p['delta'])} ({_fmt(p['runKm'])} km/uge, {_fmt(p['hard'])} hårde pas/uge, "
                f"{_fmt(p['z45'], 0)} min Z4–5/uge)" for p in rises
            ) + "."
        )
    falls = sorted((p for p in phase_rows if p["direction"] == "down" and p["weeks"] >= 2 and p["start"] >= since), key=lambda p: p["delta"])[:2]
    if falls:
        texts = []
        for p in sorted(falls, key=lambda p: p["start"], reverse=True):
            before = phase_training({"start": (date.fromisoformat(p["start"]) - timedelta(weeks=8)).isoformat(),
                                     "end": (date.fromisoformat(p["start"]) - timedelta(days=1)).isoformat()}, weekly)
            p["before8w"] = before
            event = next((e for e in (events or KEY_EVENTS) if p["start"] <= e["date"] <= p["end"]
                          or 0 <= (date.fromisoformat(p["start"]) - date.fromisoformat(e["date"])).days <= 14), None)
            texts.append(f"{_date_dk(p['start'])}–{_date_dk(p['end'])} ({_signed(p['delta'])}"
                         + ((", omkring " if p["start"] <= event["date"] else ", efter ") + event["label"] if event else "") + "): "
                         + f"løb {_fmt(before['runKm'])} → {_fmt(p['runKm'])} km/uge, hårde pas {_fmt(before['hard'])} → {_fmt(p['hard'])}/uge, "
                         + f"zone 4–5 {_fmt(before['z45'], 0)} → {_fmt(p['z45'], 0)} min/uge (8 uger før → under faldet)")
        bullets.append("Før dine største fald: " + "; ".join(texts) + ".")

    road = None
    if current:
        need = round(GOAL_VO2MAX - current, 1)
        rates = [p["ratePerWeek"] for p in phase_rows if p["direction"] == "up" and p["weeks"] >= 2 and p["start"] >= since and p["ratePerWeek"]]
        rate = round(median(rates), 2) if rates else None
        weeks_needed = math.ceil(need / rate) if rate and need > 0 else None
        plan_stats = None
        if plan:
            by_week: dict[int, dict[str, float]] = {}
            for row in plan:
                week = by_week.setdefault(row.get("week") or 0, {"km": 0.0, "hard": 0})
                week["km"] += float(row.get("est_distance_km") or 0)
                week["hard"] += 1 if row.get("hard") else 0
            if by_week:
                plan_stats = {"weeks": len(by_week), "km": round(mean(w["km"] for w in by_week.values()), 1),
                              "hard": round(mean(w["hard"] for w in by_week.values()), 1)}
        road = {"current": current, "goal": GOAL_VO2MAX, "need": need, "ratePerWeek": rate, "weeksNeeded": weeks_needed,
                "rateCount": len(rates), "plan": plan_stats,
                "upKm": compare["runKm"]["up"] if wins else None, "upHard": compare["hard"]["up"] if wins else None,
                "vdotGoal": round(vdot(5000, goal_seconds), 1), "fiveKAt60": round(time_for_vdot(GOAL_VO2MAX))}
        lines = []
        if need <= 0:
            lines.append(f"Du er på {_fmt(current)} – målet på {_fmt(GOAL_VO2MAX, 0)} er nået. Hold blokken med 2 hårde pas/uge for at blive der.")
        else:
            text = f"Du mangler {_fmt(need)} (fra {_fmt(current)} til {_fmt(GOAL_VO2MAX, 0)})."
            if rate and weeks_needed:
                text += (f" I dine stigningsperioder (n = {len(rates)}, mindst 2 uger) steg den med median {_fmt(rate, 2)} pr. uge, "
                         f"så det svarer til ca. {weeks_needed} ugers målrettet træning.")
            lines.append(text)
        if plan_stats and rule:
            plan_weeks_ok = sum(1 for w in by_week.values() if w["hard"] >= 2 and w["km"] >= rule["kmCut"])
            lines.append(
                f"5K-planen har i snit {_fmt(plan_stats['km'])} km og {_fmt(plan_stats['hard'])} hårde pas pr. uge – over dit snit i stigningsperioder "
                f"({_fmt(compare['runKm']['up'])} km, {_fmt(compare['hard']['up'])} hårde pas). {plan_weeks_ok} af planens {plan_stats['weeks']} uger "
                f"rammer mønsteret ≥ 2 hårde pas og ≥ {rule['kmCut']} km, som historisk gav {_signed(rule['delta'])} pr. 3 uger."
            )
        lines.append(
            f"Til sammenligning: sub {int(goal_seconds // 60)}:{int(goal_seconds % 60):02d} på 5 km svarer til VDOT {_fmt(road['vdotGoal'])} "
            f"(Daniels' formel), og VDOT 60 svarer til ca. {int(road['fiveKAt60'] // 60)}:{int(road['fiveKAt60'] % 60):02d}. "
            "Garmins VO₂max er ikke det samme tal som VDOT, så brug det som pejlemærke, ikke facit."
        )
        latest_fall = next((p for p in reversed(phase_rows) if p["direction"] == "down" and p.get("before8w")), None)
        if latest_fall and plan_stats:
            lines.append(
                f"Siden {_date_dk(latest_fall['start'])} har du ligget på {_fmt(latest_fall['runKm'])} km og {_fmt(latest_fall['hard'])} hårde pas pr. uge "
                f"(mod {_fmt(latest_fall['before8w']['runKm'])} km og {_fmt(latest_fall['before8w']['hard'])} i de 8 uger før). "
                f"Planen løfter det til {_fmt(plan_stats['km'])} km og {_fmt(plan_stats['hard'])} hårde pas – det er det, der skal vende kurven."
            )
        if plan and today and weeks_needed:
            plan_end = max(row["date"] for row in plan if row.get("date"))
            weeks_left = (date.fromisoformat(plan_end) - today).days / 7
            road["planEnd"] = plan_end
            road["weeksLeft"] = round(weeks_left, 1)
            if weeks_needed <= weeks_left:
                lines[0] += f" Planen slutter {_date_dk(plan_end)} ({_fmt(weeks_left)} uger), så 60 kan nås inden løbet, hvis stigningstakten gentager sig."
            else:
                lines[0] += f" Planen slutter {_date_dk(plan_end)} ({_fmt(weeks_left)} uger), så med den takt når du først 60 lidt efter løbet."
        road["lines"] = lines
    return {
        "windowWeeks": WINDOW_WEEKS, "windows": len(wins), "correlations": corr, "compare": compare,
        "rule": rule, "phases": phase_rows, "bullets": bullets[:5], "road": road,
        "definitions": {"hard": f"aerob TE ≥ {_fmt(HARD_AEROBIC)} eller anaerob TE ≥ {_fmt(HARD_ANAEROBIC)} (løb/cykel; langture ≥ {_fmt(LONG_RUN_KM, 0)} km og cykelture ≥ 2,5 t tæller som volumen)",
                        "long": f"løb ≥ {_fmt(LONG_RUN_KM, 0)} km"},
    }


def fitness_age(raw: Any) -> dict[str, Any] | None:
    if not isinstance(raw, dict) or raw.get("fitnessAge") is None:
        return None
    comp = raw.get("components") or {}
    def val(key: str) -> Any:
        item = comp.get(key)
        return item.get("value") if isinstance(item, dict) else None
    return {
        "chronological": raw.get("chronologicalAge"),
        "fitnessAge": round(float(raw["fitnessAge"]), 1),
        "achievable": round(float(raw["achievableFitnessAge"]), 1) if isinstance(raw.get("achievableFitnessAge"), (int, float)) else None,
        "previous": round(float(raw["previousFitnessAge"]), 1) if isinstance(raw.get("previousFitnessAge"), (int, float)) else None,
        "components": {"restingHr": val("rhr"), "bmi": val("bmi"), "vigorousDaysAvg": val("vigorousDaysAvg"),
                       "vigorousMinutesAvg": val("vigorousMinutesAvg")},
        "updated": (raw.get("lastUpdated") or "")[:10] or None,
    }


def build_payload(rows: Any, activities: list[dict[str, Any]], today: date, fitness: Any = None,
                  plan: list[dict[str, Any]] | None = None, races: list[dict[str, Any]] | None = None,
                  goal_seconds: float = 1200) -> dict[str, Any]:
    series = rows if isinstance(rows, dict) and "run" in rows else parse_maxmet(rows)
    run, run_out = clean_series(series.get("run") or [])
    cycling, cyc_out = clean_series(series.get("cycling") or [])
    latest = run[-1] if run else None
    events = list(KEY_EVENTS)
    for race in races or []:
        if isinstance(race, dict) and race.get("date") and all(e["date"] != race["date"] for e in events):
            name = str(race.get("race") or race.get("name") or "Løb")
            short = "Ironman" if "ironman" in name.lower() else name
            events.append({"date": race["date"], "label": f"{short} {race['date'][:4]}", "kind": "race"})
    around = []
    for event in events:
        before = value_on(run, (date.fromisoformat(event["date"]) - timedelta(days=1)).isoformat())
        on = value_on(run, event["date"])
        after = [row for row in run if event["date"] < row["date"] <= (date.fromisoformat(event["date"]) + timedelta(days=56)).isoformat()]
        around.append({**event, "before": before, "on": on,
                       "after4w": value_on(after, (date.fromisoformat(event["date"]) + timedelta(days=28)).isoformat()) if after else None,
                       "after8w": after[-1] if after else None})
    start = date.fromisoformat(run[0]["date"]) - timedelta(days=28) if run else today
    zoned = sorted(a["date"] for a in activities if sum(a.get("hrZones") or []) > 0 and a.get("date"))
    weekly = weekly_training(activities, start, today)
    return {
        "today": today.isoformat(),
        "current": latest,
        "currentCycling": cycling[-1] if cycling else None,
        "trend": {str(days): trend(run, today, days) for days in (7, 30, 90)},
        "trendCycling": {str(days): trend(cycling, today, days) for days in (7, 30, 90)},
        "peak": peak(run),
        "peakCycling": peak(cycling),
        "goal": GOAL_VO2MAX,
        "events": sorted(events, key=lambda e: e["date"]),
        "around": around,
        "history": {"run": run, "cycling": cycling},
        "daily": daily_rows(run, cycling, today),
        "weekly": weekly,
        "analysis": analysis(run, weekly, plan, latest["value"] if latest else None, goal_seconds,
                             since=zoned[0] if zoned else None, today=today, events=sorted(events, key=lambda e: e["date"])),
        "fitnessAge": fitness_age(fitness),
        "first": run[0]["date"] if run else None,
        "outliers": {"run": run_out, "cycling": cyc_out},
        "zonesFrom": zoned[0] if zoned else None,
    }


# --- Fetching (Garmin client) and a small on-disk cache -------------------------------------

def cache_path() -> "Path":
    from pathlib import Path
    import os
    configured = os.getenv("VO2MAX_CACHE")
    return Path(configured).expanduser() if configured else Path.home() / ".cache" / "garmin-mcp" / "vo2max_history.json"


def fetch_range(client: Any, start: date, end: date) -> dict[str, list[dict[str, Any]]]:
    """Max-metrics (running = 'generic', cycling) between two dates, in chunks of at most a year."""
    out: dict[str, list[dict[str, Any]]] = {"run": [], "cycling": []}
    cursor = start
    while cursor <= end:
        chunk_end = min(end, cursor + timedelta(days=365))
        parsed = parse_maxmet(client.get_max_metrics_range(cursor.isoformat(), chunk_end.isoformat()) or [])
        for sport in out:
            out[sport] = merge_series(out[sport], parsed[sport])
        cursor = chunk_end + timedelta(days=1)
    return out


def fetch_history(client: Any, today: date, refresh: bool = False, earliest_year: int = 2010) -> dict[str, Any]:
    """Full history, cached on disk. The cache keeps old values; the last 45 days are always re-read."""
    import json
    path = cache_path()
    cached: dict[str, Any] | None = None
    if path.exists() and not refresh:
        try:
            cached = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            cached = None
    if cached and cached.get("run") is not None:
        recent = fetch_range(client, today - timedelta(days=45), today)
        series = {sport: merge_series(cached.get(sport) or [], recent[sport]) for sport in ("run", "cycling")}
    else:
        series = {"run": [], "cycling": []}
        empty = 0
        for year in range(today.year, earliest_year - 1, -1):
            start = date(year, 1, 1)
            end = min(today, date(year, 12, 31))
            chunk = fetch_range(client, start, end)
            if not chunk["run"] and not chunk["cycling"]:
                empty += 1
                if empty >= 2:
                    break
                continue
            empty = 0
            for sport in series:
                series[sport] = merge_series(series[sport], chunk[sport])
    series["fetchedAt"] = today.isoformat()
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(series), encoding="utf-8")
    except OSError:
        pass
    return series


def compact_history(series: dict[str, list[dict[str, Any]]]) -> dict[str, Any]:
    """MCP-friendly view: cleaned series, removed spikes, latest and peak per sport."""
    out: dict[str, Any] = {}
    for sport, label in (("run", "running"), ("cycling", "cycling")):
        kept, removed = clean_series(series.get(sport) or [])
        out[label] = {"values": kept, "latest": kept[-1] if kept else None, "peak": peak(kept),
                      "count": len(kept), "removedSpikes": removed}
    return out
