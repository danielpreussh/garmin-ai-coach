from datetime import date, timedelta

from garmin_mcp import vo2max as v


def row(day, run=None, cycling=None):
    out = {"generic": None, "cycling": None}
    if run is not None:
        out["generic"] = {"calendarDate": day, "vo2MaxPreciseValue": run, "vo2MaxValue": round(run)}
    if cycling is not None:
        out["cycling"] = {"calendarDate": day, "vo2MaxPreciseValue": cycling}
    return out


def series(pairs):
    return [{"date": d, "value": x} for d, x in pairs]


def test_parse_maxmet_splits_sports_and_dedupes():
    rows = [row("2026-08-16", 59.4, 60.8), row("2026-08-14", 59.4), row("2026-08-16", 59.5), {"generic": {"calendarDate": "2026-08-01", "vo2MaxPreciseValue": None, "vo2MaxValue": 59}}]
    parsed = v.parse_maxmet(rows)
    assert parsed["run"] == series([("2026-08-01", 59.0), ("2026-08-14", 59.4), ("2026-08-16", 59.5)])
    assert parsed["cycling"] == series([("2026-08-16", 60.8)])
    assert v.parse_maxmet(None) == {"run": [], "cycling": []}


def test_clean_series_removes_one_off_spikes_only():
    data = series([("2026-02-12", 52.3), ("2026-02-14", 52.3), ("2026-02-18", 52.3), ("2026-02-19", 46.3), ("2026-02-20", 45.9),
                   ("2026-02-26", 53.1), ("2026-03-01", 52.7), ("2026-03-03", 52.7), ("2026-03-05", 53.0)])
    kept, removed = v.clean_series(data)
    assert [r["date"] for r in removed] == ["2026-02-19", "2026-02-20"]
    assert all(r["value"] > 52 for r in kept)
    steady = series([("2026-01-0%d" % i, 50 + i * 0.4) for i in range(1, 9)])   # a real, gradual rise stays
    assert v.clean_series(steady)[1] == []


def test_trend_peak_and_value_on():
    run = series([("2026-08-05", 59.5), ("2026-08-16", 59.4), ("2026-09-13", 58.0), ("2026-10-09", 57.1)])
    today = date(2026, 10, 10)
    assert v.value_on(run, "2026-08-20") == {"date": "2026-08-16", "value": 59.4}
    assert v.trend(run, today, 30) == {"days": 30, "delta": -2.3, "from": 59.4, "fromDate": "2026-08-16"}
    assert v.trend(run, today, 90)["delta"] is None          # nothing before 12 Jul in this sample
    assert v.peak(run) == {"value": 59.5, "date": "2026-08-05"}
    assert v.peak([]) is None


def test_daily_rows_forward_fill_and_cycling_window():
    rows = v.daily_rows(series([("2026-10-01", 57.5), ("2026-10-03", 57.3)]), series([("2026-10-02", 60.0)]), date(2026, 10, 4))
    assert [r["run"] for r in rows] == [57.5, 57.5, 57.3, 57.3]
    assert [r["cycling"] for r in rows] == [None, 60.0, None, None]   # not extended past the last cycling value
    assert rows[2]["measured"] is True


def test_is_hard_and_weekly_training():
    acts = [
        {"date": "2026-10-05", "sport": "run", "type": "running", "distance": 10000, "aerobic": 3.8, "anaerobic": 1.0, "hrZones": [0, 0, 0, 600, 300]},
        {"date": "2026-10-06", "sport": "run", "type": "running", "distance": 20000, "aerobic": 4.2, "anaerobic": 0.2, "hrZones": [0, 0, 0, 60, 0]},
        {"date": "2026-10-07", "sport": "run", "type": "running", "distance": 6000, "aerobic": 2.5, "anaerobic": 2.4, "hrZones": [0, 0, 0, 0, 0]},
        {"date": "2026-10-08", "sport": "ride", "type": "road_biking", "distance": 40000, "moving": 5400, "aerobic": 3.0, "hrZones": []},
        {"date": "2026-10-08", "sport": "other", "type": "multi_sport", "distance": 99999},
    ]
    assert [v.is_hard(a) for a in acts] == [True, False, True, False, False]   # 20 km = long run, counts as volume
    week = v.weekly_training(acts, date(2026, 10, 5), date(2026, 10, 11))[0]
    assert week == {"week": "2026-10-05", "runKm": 36.0, "longKm": 20.0, "longest": 20.0, "z45": 16.0, "hard": 2, "rideH": 1.5, "runs": 3}


def test_phases_zigzag():
    run = series([("2026-01-01", 50.0), ("2026-02-01", 51.5), ("2026-03-01", 53.0), ("2026-04-01", 52.5), ("2026-05-01", 51.0), ("2026-06-01", 52.4)])
    out = v.phases(run)
    assert [(p["start"], p["end"], p["delta"]) for p in out] == [("2026-01-01", "2026-03-01", 3.0), ("2026-03-01", "2026-05-01", -2.0), ("2026-05-01", "2026-06-01", 1.4)]
    assert out[0]["direction"] == "up" and out[1]["direction"] == "down"


def test_vdot_matches_daniels_tables():
    assert round(v.vdot(5000, 17 * 60 + 30), 1) == 58.2
    assert abs(v.time_for_vdot(60) - 1023) < 3                  # ~17:03


def test_fitness_age_compact():
    raw = {"chronologicalAge": 32, "fitnessAge": 24.94977, "achievableFitnessAge": 25.658, "previousFitnessAge": 25.1,
           "components": {"rhr": {"value": 38}, "bmi": {"value": 24.8}, "vigorousDaysAvg": {"value": 3.3}, "vigorousMinutesAvg": {"value": 193.5}},
           "lastUpdated": "2026-10-10T00:00:00.0"}
    out = v.fitness_age(raw)
    assert out["fitnessAge"] == 24.9 and out["achievable"] == 25.7 and out["chronological"] == 32
    assert out["components"]["restingHr"] == 38 and out["updated"] == "2026-10-10"
    assert v.fitness_age({}) is None and v.fitness_age(None) is None


def test_build_payload_end_to_end():
    start = date(2026, 1, 5)
    rows, acts = [], []
    value = 52.0
    for week in range(30):
        monday = start + timedelta(weeks=week)
        build = week < 15
        value += 0.4 if build else -0.3
        rows.append(row((monday + timedelta(days=2)).isoformat(), round(value, 1)))
        for day, km, aerobic in ((1, 10, 3.9 if build else 2.5), (3, 8, 3.7 if build else 2.4), (6, 18, 3.0)):
            acts.append({"date": (monday + timedelta(days=day)).isoformat(), "sport": "run", "type": "running",
                         "distance": km * 1000 * (1 if build else 0.6), "aerobic": aerobic, "anaerobic": 1.0,
                         "hrZones": [0, 0, 0, 900 if build else 120, 300 if build else 0]})
    plan = [{"date": "2026-08-10", "week": 1, "est_distance_km": 50, "hard": True}, {"date": "2026-08-11", "week": 1, "est_distance_km": 5, "hard": True}]
    payload = v.build_payload(rows, acts, date(2026, 8, 1), None, plan, [{"race": "IRONMAN Copenhagen", "date": "2026-05-17"}])
    assert payload["current"]["value"] == rows[-1]["generic"]["vo2MaxPreciseValue"]
    assert payload["peak"]["value"] == 58.0
    assert any(e["label"] == "Ironman 2026" for e in payload["events"])
    a = payload["analysis"]
    assert a["compare"]["hard"]["up"] > a["compare"]["hard"]["down"]
    assert a["compare"]["runKm"]["up"] > a["compare"]["runKm"]["down"]
    assert 3 <= len(a["bullets"]) <= 5 and all("–" not in b[:3] for b in a["bullets"])
    assert a["road"]["need"] == round(60 - payload["current"]["value"], 1) and a["road"]["lines"]
    assert len(payload["daily"]) == (date(2026, 8, 1) - date.fromisoformat(payload["first"])).days + 1
