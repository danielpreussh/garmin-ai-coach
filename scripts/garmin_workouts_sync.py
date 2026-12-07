#!/usr/bin/env python3
"""No-AI sync: planned run sessions (plan.json, built from Google Calendar) -> structured
Garmin Connect workouts scheduled on their date (syncs to the Epix).

Idempotent via $COACH_STATE_DIR/garmin_workouts.json (session key -> workoutId + hash).
Only ever deletes workouts listed in that state file (all named 'DP 5K: ...').

Usage: garmin_workouts_sync.py [--dry-run] [--days 14]
"""
from __future__ import annotations

import argparse, hashlib, json, logging, os, re, sys
from datetime import date, datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from garmin_mcp import workouts as W  # noqa: E402

TZ = ZoneInfo("Europe/Copenhagen")
STATE_DIR = Path(os.getenv("COACH_STATE_DIR", "./coach-state"))
STATE = STATE_DIR / "garmin_workouts.json"
PLAN_CANDIDATES = [os.getenv("PLAN_PATH") or "", "plan.json", str(STATE_DIR / "plan.json")]
log = logging.getLogger("workouts_sync")

EASY = (285, 320)      # 4:45-5:20/km
LONG = (285, 315)      # 4:45-5:15/km
JOG = (330, 420)       # recovery jog
NUM = r"(\d+(?:[.,]\d+)?)"
X = r"\s*[×xX]\s*"


def p(s: int) -> str:
    return f"{s // 60}:{s % 60:02d}"


def rng(lo: int, hi: int) -> str:
    return f"{p(lo)}-{p(hi)}"


def num(s: str) -> float:
    return float(s.replace(",", "."))


def km_range(text: str) -> float | None:
    m = re.search(NUM + r"\s*(?:[–-]\s*" + NUM + r")?\s*km", text)
    if not m:
        return None
    a = num(m.group(1)); b = num(m.group(2)) if m.group(2) else a
    return round((a + b) / 2, 1)


def dur_s(val: float, unit: str) -> float:
    return val * 60 if unit.startswith("min") else val


def strides_block(n: int, sec: int, desc: str = "Strides") -> dict:
    return {"type": "repeat", "times": n, "steps": [
        {"type": "interval", "duration_s": sec, "description": desc + " – glidende acceleration, ikke sprint"},
        {"type": "recovery", "duration_s": 60, "description": "Gå/jog tilbage"}]}


def warmup_steps(e: dict) -> list[dict]:
    txt = e.get("warmup") or "2–3 km rolig + 4 strides"
    steps = [{"type": "warmup", "distance_km": km_range(txt) or 2.5, "pace": rng(*EASY), "description": "Rolig opvarmning"}]
    m = re.search(r"(\d+)\s*(?:stigningsløb|strides)", txt)
    if m:
        steps.append(strides_block(int(m.group(1)), 20))
    return steps


def cooldown_steps(e: dict) -> list[dict]:
    txt = e.get("cooldown") or "2 km"
    return [{"type": "cooldown", "distance_km": km_range(txt) or 2.0, "pace": rng(330, 390), "description": "Rolig nedkøling"}]


def hard_target(e: dict, pace_s: int | None, kind: str) -> str:
    if not pace_s:
        tp = e.get("target_pace_s") or []
        pace_s = tp[0] if tp else (208 if kind == "int" else 230)
    return rng(pace_s - 5, pace_s + 3) if kind == "int" else rng(pace_s - 5, pace_s + 5)


def recovery_step(text: str) -> dict:
    m = re.search(NUM + r"\s*(sek|s|min)\b[^,]*?(jog|pause|gå|mellem)", text)
    if m:
        return {"type": "recovery", "duration_s": dur_s(num(m.group(1)), m.group(2)), "pace": rng(*JOG), "description": "Jog"}
    m = re.search(NUM + r"\s*m\s*(jog|pause|gå)", text)
    if m:
        return {"type": "recovery", "distance_m": num(m.group(1)), "pace": rng(*JOG), "description": "Jog"}
    return {"type": "recovery", "duration_s": 90, "pace": rng(*JOG), "description": "Jog"}


def main_set(e: dict, line: str, kind: str) -> list[dict]:
    """Parse '6×800 m @ 3:28/km, 90 s jog mellem' / '3×10 min @ 3:50/km, 2 min jog' etc."""
    pm = re.search(r"@\s*(\d:\d\d)", line)
    pace = W.parse_pace(pm.group(1)) if pm else None
    tgt = hard_target(e, pace, kind)
    m = re.search(r"(\d+)" + X + NUM + r"\s*(km|m|min|sek|s)\b", line)
    if m:
        n, val, unit = int(m.group(1)), num(m.group(2)), m.group(3)
        work = {"type": "interval", "pace": tgt, "description": line[:120]}
        if unit == "km":
            work["distance_m"] = val * 1000
        elif unit == "m":
            work["distance_m"] = val
        else:
            work["duration_s"] = dur_s(val, unit)
        return [{"type": "repeat", "times": n, "steps": [work, recovery_step(line)]}]
    m = re.search(NUM + r"\s*(km|min)\b", line)  # continuous tempo e.g. '20 min tærskel' / '5 km tidsprøve'
    if m:
        step = {"type": "interval", "pace": tgt, "description": line[:120]}
        if m.group(2) == "km":
            step["distance_km"] = num(m.group(1))
        else:
            step["duration_s"] = num(m.group(1)) * 60
        return [step]
    raise W.WorkoutError(f"cannot parse main set: {line!r}")


_TRAINING = re.compile(
    r"🏃|💪|\[dp-plan\]|\b(rolig|interval\w*|tærskel|tempo|langtur|test|tidsprøve|løb|styrke|stigningsløb|strides|"
    r"restitution|bakke\w*|easy|threshold|race)\b|\d+(?:[.,]\d+)?\s*(?:-\s*\d+(?:[.,]\d+)?\s*)?km\b|\b\d+\s*[x×]\s*\d+",
    re.IGNORECASE,
)


def is_training(e: dict) -> bool:
    """Only real training sessions; meetings/interviews etc. from the calendar are ignored."""
    return bool(_TRAINING.search(str(e.get("title") or "")))


def classify(e: dict) -> str | None:
    t = f"{e.get('type','')} {e.get('title','')}".lower()
    if any(k in t for k in ("styrke", "hvile", "rest", "strength")) and not any(k in t for k in ("rolig", "løb:")):
        return None
    if "test" in t or "tidsprøve" in t or "løb 5 km" in t or "race" in t:
        return "test"
    if "interval" in t or "bakke" in t:
        return "int"
    if "tærskel" in t or "tempo" in t:
        return "thr"
    if "lang" in t:
        return "long"
    if "rolig" in t or "easy" in t or "restitution" in t:
        return "easy"
    return None


def steps_for(e: dict) -> list[dict] | None:
    kind = classify(e)
    if not kind:
        return None
    mains = [str(x) for x in (e.get("main") or [])] or [e.get("title", "")]
    if kind in ("int", "thr", "test"):
        steps = warmup_steps(e)
        for line in mains:
            if ("stigningsløb" in line.lower() or "strides" in line.lower()) and not re.search(r"@", line):
                continue
            if kind == "test" and not re.search(r"\d", line):
                continue
            steps += main_set(e, line, "thr" if kind == "thr" else "int")
        return steps + cooldown_steps(e)
    zone = LONG if kind == "long" else EASY
    dist = None
    for line in mains + [e.get("title", "")]:
        if ("stigningsløb" in line.lower() or "strides" in line.lower()) and "km" not in line:
            continue
        dist = km_range(line)
        if dist:
            break
    run = {"type": "interval", "pace": rng(*zone), "description": "Rolig – puls under ca. 145"}
    if dist:
        run["distance_km"] = dist
    else:
        run["duration_s"] = int(e.get("est_duration_min") or 45) * 60
    steps = [run]
    for line in mains:
        m = re.search(r"(\d+)" + X + r"(\d+)\s*(sek|s)\b.*(?:stigningsløb|strides)", line, re.I)
        if m:
            steps.append(strides_block(int(m.group(1)), int(m.group(2))))
    if len(steps) > 1:
        steps.append({"type": "cooldown", "duration_s": 300, "pace": rng(330, 390), "description": "Rolig jog"})
    return steps


def clean_title(t: str) -> str:
    return re.sub(r"[^\w\s:×x@.,/+()–-]", "", t, flags=re.UNICODE).strip()


def load_plan() -> list[dict]:
    for c in PLAN_CANDIDATES:
        if c and Path(c).is_file():
            data = json.loads(Path(c).read_text(encoding="utf-8"))
            return data if isinstance(data, list) else data.get("sessions") or data.get("plan") or []
    raise SystemExit("no plan.json found")


def build_desired(days: int) -> dict:
    today = datetime.now(TZ).date()
    end = today + timedelta(days=days - 1)
    out = {}
    for e in load_plan():
        try:
            d = date.fromisoformat(str(e.get("date")))
        except ValueError:
            continue
        if not today <= d <= end:
            continue
        if not is_training(e):
            continue
        steps = steps_for(e)
        if not steps:
            continue
        name = f"{d.strftime('%d/%m')} {clean_title(e.get('title',''))}"[:70]
        desc = (e.get("description") or "")[:900]
        payload = W.build_running_workout(name, steps, desc)
        h = hashlib.sha256(json.dumps([d.isoformat(), payload], sort_keys=True).encode()).hexdigest()[:16]
        key = f"{d.isoformat()}|{e.get('event_id') or name}"
        out[key] = {"date": d.isoformat(), "name": payload["workoutName"], "hash": h, "payload": payload}
    return out


def client():
    from garminconnect import Garmin
    g = Garmin()
    g.login(tokenstore=os.getenv("GARMINTOKENS", "~/.garminconnect"))
    return g


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--days", type=int, default=14)
    a = ap.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s", stream=sys.stdout)
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    state = json.loads(STATE.read_text()) if STATE.exists() else {"sessions": {}}
    have = state.setdefault("sessions", {})
    want = build_desired(a.days)
    today = datetime.now(TZ).date().isoformat()

    to_delete = [k for k, v in have.items() if (k not in want and v["date"] >= today) or (k in want and want[k]["hash"] != v["hash"])]
    to_create = [k for k in want if k not in have or have[k]["hash"] != want[k]["hash"]]
    for k in to_delete:
        log.info("DELETE %s workoutId=%s", k, have[k]["workoutId"])
    for k in to_create:
        log.info("CREATE %s %s (%d s, %d m)", want[k]["date"], want[k]["name"],
                 want[k]["payload"]["estimatedDurationInSecs"], want[k]["payload"]["estimatedDistanceInMeters"])
        if a.dry_run:
            for line in W.summarize_workout(want[k]["payload"]).get("steps", []):
                log.info("    %s", line)
    if a.dry_run:
        log.info("dry run: %d create, %d delete, %d unchanged", len(to_create), len(to_delete), len(want) - len(to_create))
        return 0
    if not to_create and not to_delete:
        log.info("nothing to do (%d sessions in sync)", len(want))
        return 0
    g = client()
    errors = 0
    for k in to_delete:
        wid = have[k]["workoutId"]
        try:
            name = (g.get_workout_by_id(wid) or {}).get("workoutName", "")
            if W.is_dp_workout(name):
                g.delete_workout(wid)
            else:
                log.warning("workout %s not a DP workout (%r); not deleting", wid, name)
        except Exception as exc:  # already gone etc.
            log.warning("delete %s failed: %s", wid, str(exc)[:200])
        have.pop(k, None)
    for k in to_create:
        w = want[k]
        try:
            created = g.upload_workout(w["payload"]) or {}
            wid = created.get("workoutId")
            have[k] = {"date": w["date"], "name": w["name"], "hash": w["hash"], "workoutId": wid}
            sched = g.schedule_workout(wid, w["date"]) or {}
            have[k]["scheduleId"] = sched.get("workoutScheduleId") or sched.get("scheduledWorkoutId") or sched.get("id")
            log.info("created %s -> workoutId=%s scheduled %s", w["name"], wid, w["date"])
        except Exception as exc:
            errors += 1
            log.error("create %s failed: %s", k, str(exc)[:300])
        STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False))
    state["updated"] = datetime.now(TZ).isoformat(timespec="seconds")
    STATE.write_text(json.dumps(state, indent=2, ensure_ascii=False))
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
