from datetime import date

from garmin_mcp import race_tools as rt

TODAY = date(2026, 10, 26)


def run_year(km_per_week=60, long_run=False):
    runs = []
    for i in range(1, 40):
        day = date(2026, 9, 15).toordinal() + i
        d = date.fromordinal(day).isoformat()
        hard = i % 3 == 0
        runs.append({"date": d, "km": 26.0 if (long_run and i == 30) else 10.0, "pace": 240 if hard else 300,
                     "hr": 165 if hard else 140, "te": "TEMPO" if hard else "AEROBIC_BASE", "race": False,
                     "splits": {"5000": 1080, "10000": 2250} if hard else {}})
    weeks = [{"from": f"2026-09-{d:02d}", "km": km_per_week} for d in (7, 14, 21, 28)]
    weeks += [{"from": "2026-10-05", "km": km_per_week}, {"from": "2026-10-12", "km": km_per_week},
              {"from": "2026-10-19", "km": km_per_week}, {"from": "2026-10-26", "km": 5}]
    return {"list": runs, "weeks": weeks}


def test_daniels_time_is_plausible():
    assert 1050 < rt.daniels_time(57, 5000) < 1100
    assert rt.daniels_time(57, 42195) > 9 * 1050


def test_forecast_interval_and_confidence():
    fc = rt.race_forecast("5k", TODAY, run_year(), garmin_seconds=1040, vo2=57, goal_seconds=1050)
    assert fc["low"] < fc["seconds"] < fc["high"]
    assert 30 <= fc["confidence"] <= 85 and fc["confidence"] % 5 == 0
    assert fc["text"].endswith("%")


def test_marathon_confidence_drops_without_volume_and_long_runs():
    good = rt.race_forecast("marathon", TODAY, run_year(80, long_run=True), 10200, 57)
    poor = rt.race_forecast("marathon", TODAY, run_year(25), 10200, 57)
    assert poor["confidence"] < good["confidence"]
    assert poor["seconds"] > good["seconds"]


def test_weight_above_race_weight_lowers_confidence():
    base = rt.race_forecast("5k", TODAY, run_year(), 1040, 57)
    heavy = rt.race_forecast("5k", TODAY, run_year(), 1040, 57, weight_now=76, race_weight=72)
    assert heavy["confidence"] < base["confidence"]


def test_no_data_gives_none():
    assert rt.race_forecast("5k", TODAY, {"list": []}) is None


def test_aerobic_trend_uses_easy_runs_only():
    data = {"list": [
        {"date": "2026-01-10", "km": 10, "pace": 330, "hr": 152, "te": "AEROBIC_BASE"},
        {"date": "2026-10-10", "km": 10, "pace": 300, "hr": 152, "te": "AEROBIC_BASE"},
        {"date": "2026-10-11", "km": 10, "pace": 220, "hr": 170, "te": "VO2MAX"},
        {"date": "2025-12-10", "km": 10, "pace": 400, "hr": 152, "te": "AEROBIC_BASE"},
    ]}
    trend = rt.aerobic_trend(data, TODAY)
    assert [row["month"] for row in trend["series"]] == ["2026-01", "2026-10"]
    assert trend["change"] == 30 and trend["headline"] == "Du løber hurtigere på samme puls"


def test_weight_settings_slow_the_forecast():
    light = rt.race_forecast("5k", TODAY, run_year(), 1040, 57, weight_now=96, race_weight=96)
    heavy = rt.race_forecast("5k", TODAY, run_year(), 1040, 57, weight_now=99, race_weight=96)
    assert heavy["seconds"] > light["seconds"] and heavy["confidence"] < light["confidence"]
    assert rt.CURRENT_WEIGHT_KG > 0 and rt.RACE_WEIGHT_KG > 0


def test_fuel_plan():
    m = rt.fuel_plan("marathon", 2 * 3600 + 50 * 60)
    assert 4.5 <= m["carbsPerKm"] <= 5.5 and 30 <= m["fluidPerKm"] <= 40
    assert rt.fuel_plan("5k", 1050)["carbsPerKm"] == 0


def _interval_year(day="2026-10-27", pace=190.0, n=12):
    laps = []
    for _ in range(n):
        laps.append({"type": "INTERVAL", "distanceM": 400, "paceSecondsPerKm": pace})
        laps.append({"type": "RECOVERY", "distanceM": 200, "paceSecondsPerKm": 420})
    from garmin_mcp import race_tools as rt
    return {"list": [{"date": day, "km": 11, "te": "VO2MAX", "name": "12x400", "splits": {}, "reps": rt.work_reps(laps)}], "weeks": []}


def test_interval_estimate_uses_conservative_factor():
    from datetime import date
    from garmin_mcp import race_tools as rt
    day, seconds, reps = rt.interval_estimate(_interval_year(), date(2026, 10, 27))
    assert reps == 12 and abs(seconds - 190 * 1.07 * 5) < 0.01


def test_interval_part_in_5k_not_marathon_and_old_ignored():
    from datetime import date
    from garmin_mcp import race_tools as rt
    fc = rt.race_forecast("5k", date(2026, 10, 27), _interval_year(), 1030, 56.9)
    assert "intervaller" in fc["parts"] and fc["intervalSession"]["reps"] == 12
    mar = rt.race_forecast("marathon", date(2026, 10, 27), _interval_year(), 10500, 56.9)
    assert "intervaller" not in mar["parts"]
    old = rt.race_forecast("5k", date(2026, 12, 1), _interval_year(), 1030, 56.9)
    assert "intervaller" not in old["parts"]


def test_much_faster_intervals_get_note():
    from datetime import date
    from garmin_mcp import race_tools as rt
    fc = rt.race_forecast("5k", date(2026, 10, 27), _interval_year(pace=170), 1100, 54)
    assert any("intervallerne" in note for note in fc["notes"])
