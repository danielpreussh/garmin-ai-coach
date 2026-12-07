from datetime import date

import pytest

from garmin_mcp import workouts as w


def test_name_gets_prefix_once():
    assert w.workout_name("6×800 m") == "DP 5K: 6×800 m"
    assert w.workout_name("DP 5K: 6×800 m") == "DP 5K: 6×800 m"
    with pytest.raises(w.WorkoutError):
        w.workout_name("  ")
    with pytest.raises(w.WorkoutError):
        w.workout_name("x" * 90)


def test_pace_parsing_and_range_order():
    assert w.parse_pace("3:28") == 208
    assert w.pace_range("3:32-3:24") == (204, 212)
    assert w.pace_range("3:28/km") == (208, 208)
    assert w.pace_range(["3:24", "3:32"]) == (204, 212)
    for bad in ("3.28", "2:10", "11:00", "3:28-3:30-3:40"):
        with pytest.raises(w.WorkoutError):
            w.pace_range(bad)


def test_test_session_structure():
    built = w.build_running_workout(**w.TEST_SESSION)
    assert built["workoutName"] == "DP 5K: 6×800 m @3:28"
    assert built["sportType"]["sportTypeKey"] == "running"
    steps = built["workoutSegments"][0]["workoutSteps"]
    assert [s["type"] for s in steps] == ["ExecutableStepDTO", "RepeatGroupDTO", "ExecutableStepDTO"]
    warm, rep, cool = steps
    assert warm["stepType"]["stepTypeKey"] == "warmup"
    assert warm["endCondition"]["conditionTypeKey"] == "distance" and warm["endConditionValue"] == 2500
    assert rep["numberOfIterations"] == 6 and rep["endConditionValue"] == 6.0
    assert rep["endCondition"]["conditionTypeKey"] == "iterations"
    interval, recovery = rep["workoutSteps"]
    assert interval["endConditionValue"] == 800
    assert interval["targetType"]["workoutTargetTypeKey"] == "pace.zone"
    # slower pace (3:32) is valueOne, in m/s
    assert interval["targetValueOne"] == pytest.approx(1000 / 212, abs=1e-3)
    assert interval["targetValueTwo"] == pytest.approx(1000 / 204, abs=1e-3)
    assert recovery["endCondition"]["conditionTypeKey"] == "time" and recovery["endConditionValue"] == 90
    assert interval["childStepId"] == recovery["childStepId"] == rep["childStepId"] == 1
    assert cool["stepType"]["stepTypeKey"] == "cooldown" and cool["endConditionValue"] == 2000
    assert [s["stepOrder"] for s in (warm, rep, interval, recovery, cool)] == [1, 2, 3, 4, 5]
    assert 40 * 60 < built["estimatedDurationInSecs"] < 55 * 60
    assert 10500 < built["estimatedDistanceInMeters"] < 11500


def test_summary_is_readable():
    summary = w.summarize_workout(w.build_running_workout(**w.TEST_SESSION))
    assert summary["steps"][1] == "6× (interval 800 m @ 3:24–3:32/km + recovery 90 s (Jog))"
    assert summary["steps"][0].startswith("warmup 2.5 km @ 5:00–5:20/km")


def test_hr_targets_and_time_lap_conditions():
    built = w.build_running_workout("hr", [
        {"type": "interval", "duration_s": 600, "hr": [175, 160]},
        {"type": "recovery", "lap_button": True, "hr_zone": 2},
    ])
    a, b = built["workoutSegments"][0]["workoutSteps"]
    assert a["targetType"]["workoutTargetTypeKey"] == "heart.rate.zone"
    assert (a["targetValueOne"], a["targetValueTwo"]) == (160, 175)
    assert b["endCondition"]["conditionTypeKey"] == "lap.button" and "endConditionValue" not in b
    assert b["zoneNumber"] == 2


@pytest.mark.parametrize("steps", [
    [],
    [{"type": "sprint", "duration_s": 60}],
    [{"type": "interval"}],
    [{"type": "interval", "duration_s": 60, "distance_m": 400}],
    [{"type": "interval", "distance_m": 10}],
    [{"type": "interval", "duration_s": 60, "pace": "3:30", "hr": [150, 160]}],
    [{"type": "interval", "duration_s": 60, "hr": [40, 250]}],
    [{"type": "interval", "duration_s": 60, "hr_zone": 7}],
    [{"type": "repeat", "times": 0, "steps": [{"type": "interval", "duration_s": 60}]}],
    [{"type": "repeat", "times": 3, "steps": []}],
    [{"type": "repeat", "times": 2, "steps": [{"type": "repeat", "times": 2, "steps": [
        {"type": "repeat", "times": 2, "steps": [{"type": "interval", "duration_s": 60}]}]}]}],
])
def test_invalid_input_rejected(steps):
    with pytest.raises(w.WorkoutError):
        w.build_running_workout("x", steps)


def test_ids_dates_months():
    assert w.positive_id("123", "id") == 123
    for bad in (0, -1, "abc", None, True):
        with pytest.raises(w.WorkoutError):
            w.positive_id(bad, "id")
    assert w.parse_date("2026-10-13") == date(2026, 10, 13)
    with pytest.raises(w.WorkoutError):
        w.parse_date("13-10-2026")
    assert w.months_between(date(2026, 11, 20), date(2027, 1, 5)) == [(2026, 11), (2026, 12), (2027, 1)]


def test_compact_scheduled_filters_and_dedupes():
    month = {"calendarItems": [
        {"id": 9, "itemType": "workout", "workoutId": 5, "date": "2026-10-13", "title": "DP 5K: 6×800 m @3:28",
         "sportTypeKey": "running"},
        {"id": 10, "itemType": "activity", "date": "2026-10-13", "title": "Run"},
        {"id": 11, "itemType": "workout", "workoutId": 6, "date": "2026-11-02", "title": "Other"},
    ]}
    rows = w.compact_scheduled([month, month], date(2026, 10, 1), date(2026, 10, 31))
    assert rows == [{"scheduledWorkoutId": 9, "workoutId": 5, "date": "2026-10-13", "name": "DP 5K: 6×800 m @3:28",
                     "sport": "running", "dp5k": True}]
