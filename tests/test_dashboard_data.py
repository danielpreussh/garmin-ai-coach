from datetime import date, timedelta

import json

from garmin_mcp import dashboard_data as dd


def _run(day, distance=10000.0, moving=3000.0, hr=140.0, sport="run", five_k=None):
    splits = [{"label": "5 km", "meters": 5000, "seconds": five_k, "pace": five_k / 5}] if five_k else []
    return {"date": day, "sport": sport, "sportLabel": "Løb" if sport == "run" else "Styrke", "name": "Tur",
            "distance": distance, "moving": moving, "averageHr": hr, "pace": moving / (distance / 1000) if distance else None,
            "splits": splits}


def test_personal_record_5k_uses_type_3_and_local_date():
    records = [
        {"typeId": 2, "value": 326.0},
        {"typeId": 3, "value": 1106.13, "activityId": 99, "activityStartDateTimeLocal": 1784035681000},
    ]
    pr = dd.personal_record_5k(records)
    assert pr == {"seconds": 1106.1, "date": "2026-07-14", "source": "Garmin PR"}
    assert dd.personal_record_5k([]) is None
    assert dd.personal_record_5k(None) is None


def test_prediction_rows_handles_list_and_single_dict():
    rows = dd.prediction_rows([
        {"calendarDate": "2026-10-02", "time5K": 1050},
        {"calendarDate": "2026-10-01", "time5K": 1060},
        {"calendarDate": "2026-10-03", "time5K": None},
    ])
    assert rows == [{"date": "2026-10-01", "seconds": 1060}, {"date": "2026-10-02", "seconds": 1050}]
    assert dd.prediction_rows({"calendarDate": "2026-10-10", "time5K": 1045}) == [{"date": "2026-10-10", "seconds": 1045}]
    assert dd.prediction_rows(None) == []




def test_goal_progress_without_data():
    goal = dd.goal_progress(date(2026, 10, 10), [], None, [])
    assert goal["best"] is None and goal["predicted"] is None and goal["series"] == []






def test_fueling_hint_varies_with_session_and_weight():
    hard = dd.fueling_hint({"title": "Intervaller", "hard": True}, 70.5)
    assert hard["hard"] is True and hard["calorieAdjustment"] == 0
    assert "vedligehold" in hard["calories"]
    assert "kulhydrat" in hard["carbohydrates"]
    assert hard["proteinGrams"] == 127
    easy = dd.fueling_hint({"title": "Rolig løbetur", "hard": False}, None)
    assert easy["hard"] is False and easy["calorieAdjustment"] == -350
    assert easy["proteinGrams"] is None
    assert dd.fueling_hint(None, 60)["session"] == "Hvile eller ingen planlagt træning"


def test_similar_quality_sessions_compare_latest_to_previous_matching_structure():
    activities = [
        {"id": 1, "sport": "run", "name": "5x1000 m intervaller", "date": "2026-10-01",
         "start": "2026-10-01T10:00:00", "pace": 235.0, "averageHr": 170},
        {"id": 2, "sport": "run", "name": "Easy jog", "date": "2026-10-02",
         "start": "2026-10-02T10:00:00", "pace": 300.0, "averageHr": 140},
        {"id": 3, "sport": "run", "name": "Intervals 5 x 1.0 km", "date": "2026-10-08",
         "start": "2026-10-08T10:00:00", "pace": 230.0, "averageHr": 168},
    ]
    comparisons = dd.similar_session_comparisons(activities)
    assert comparisons[3]["structure"] == "5x1km"
    assert comparisons[3]["previousDate"] == "2026-10-01"
    assert comparisons[3]["paceDelta"] == -5.0
    assert comparisons[3]["heartRateDelta"] == -2
    assert 1 not in comparisons and 2 not in comparisons


def test_injury_risk_flags_volume_jump_and_consecutive_hard_days():
    today = date(2026, 10, 12)
    baseline = [
        _run((today - timedelta(days=day)).isoformat(), distance=10000)
        for day in (10, 17, 24, 31)
    ]
    current = [
        dict(_run((today - timedelta(days=day)).isoformat(), distance=12000), aerobic=4.0)
        for day in (0, 1, 3)
    ]
    result = dd.injury_risk(baseline + current, today)
    assert result["weeklyKm"] == 36
    assert result["fourWeekAverageKm"] == 10
    assert result["increasePct"] == 260
    assert result["consecutiveHardDays"] is True
    assert result["level"] == "red" and len(result["reasons"]) == 2


def test_adaptive_week_proposal_respects_five_days_saturday_and_hard_spacing():
    today = date(2026, 10, 12)
    sessions = [
        {"eventId": f"event-{index}", "date": day, "type": kind, "title": title,
         "hard": hard, "status": status}
        for index, (day, kind, title, hard, status) in enumerate([
            ("2026-10-12", "Intervaller", "5x1000", True, "planned"),
            ("2026-10-13", "Rolig", "Rolig 8 km", False, "planned"),
            ("2026-10-14", "Rolig", "Rolig 10 km", False, "planned"),
            ("2026-10-15", "Tærskel", "3x8 min", True, "planned"),
            ("2026-10-16", "Langtur", "Langtur 16 km", False, "planned"),
        ])
    ]
    assert dd.adaptive_week_proposal(sessions, today, "BALANCED") is None
    sessions[0]["status"] = "missed"
    proposal = dd.adaptive_week_proposal(sessions, today, "UNBALANCED")
    assert proposal["available"] is True
    days = sorted(session["date"] for session in proposal["sessions"])
    assert len(days) == 5 and "2026-10-17" not in days
    hard_days = sorted(session["date"] for session in proposal["sessions"] if session["hard"])
    assert len(hard_days) == 2
    assert (date.fromisoformat(hard_days[1]) - date.fromisoformat(hard_days[0])).days > 1
    assert proposal["reason"] == "Et planlagt pas blev sprunget over."


def test_adaptive_week_proposal_refuses_more_than_two_hard_sessions():
    today = date(2026, 10, 12)
    sessions = [
        {"eventId": str(index), "date": (today + timedelta(days=index)).isoformat(),
         "type": "Intervaller" if index < 3 else "Rolig", "hard": index < 3, "status": "planned"}
        for index in range(5)
    ]
    proposal = dd.adaptive_week_proposal(sessions, today, "LOW")
    assert proposal["available"] is False
    assert "mere end to" in proposal["message"]


def test_sleep_performance_correlates_previous_night_with_hard_session():
    activities = [
        {"id": 1, "sport": "run", "date": "2026-10-01", "name": "Intervals", "aerobic": 4,
         "pace": 242, "averageHr": 175},
        {"id": 2, "sport": "run", "date": "2026-10-03", "name": "Threshold", "anaerobic": 2,
         "pace": 235, "averageHr": 170},
        {"id": 3, "sport": "run", "date": "2026-10-05", "name": "Intervals", "aerobic": 4,
         "pace": 230, "averageHr": 165},
    ]
    plan = [
        {"date": activity["date"], "target_pace_s": 240}
        for activity in activities
    ]
    sleep = {
        "2026-09-30": {"score": 60},
        "2026-10-02": {"score": 75},
        "2026-10-04": {"score": 90},
    }
    hrv = {
        "2026-09-30": {"lastNight": 50, "status": "LOW"},
        "2026-10-02": {"lastNight": 70, "status": "BALANCED"},
        "2026-10-04": {"lastNight": 90, "status": "BALANCED"},
    }
    result = dd.sleep_performance_analysis(activities, plan, sleep, hrv)
    assert result["count"] == 3
    assert result["observations"][0]["sleepDate"] == "2026-09-30"
    assert result["observations"][0]["paceDelta"] == 2
    assert result["sleepVsPaceDelta"] == -1.0
    assert result["hrvVsPaceDelta"] == -1.0


def test_race_day_plan_only_opens_in_final_week_and_splits_are_sub_1730():
    early = dd.race_day_plan(date(2026, 12, 11))
    assert early["available"] is False and early["daysLeft"] == 8
    race_week = dd.race_day_plan(date(2026, 12, 12))
    assert race_week["available"] is True and race_week["daysLeft"] == 7
    assert sum(split["seconds"] for split in race_week["splits"]) == 17 * 60 + 28
    assert len(race_week["taper"]) == 7
    assert dd.race_day_plan(date(2026, 12, 20))["passed"] is True


def test_weight_history_normalizes_grams_and_drops_invalid_rows():
    rows = dd.weight_history({"dateWeightList": [
        {"calendarDate": "2026-10-10", "weight": 74200},
        {"date": "2026-10-09", "weightInGrams": 73950},
        {"date": "not-a-date", "weight": 72000},
        {"date": "2026-10-08", "weight": 900000},
    ]})
    assert rows == [
        {"date": "2026-10-09", "value": 74.0},
        {"date": "2026-10-10", "value": 74.2},
    ]






def test_race_readiness_has_no_prediction_without_recent_valid_running_splits():
    result = dd.race_readiness(date(2026, 10, 12), [
        {"date": "2026-10-01", "sport": "run", "splits": [{"meters": 800, "seconds": 150}]},
    ])
    assert result["prediction"] is None


def test_weekly_report_uses_last_complete_week_and_weighted_heart_rate():
    activities = [
        dict(_run("2026-10-06", distance=10000, moving=3000, hr=140), aerobic=4.0),
        dict(_run("2026-10-08", distance=15000, moving=5400, hr=160), aerobic=2.0),
        dict(_run("2026-10-12", distance=20000, moving=6000, hr=180), aerobic=5.0),
        dict(_run("2026-10-07", distance=12000, moving=3600, hr=150, sport="gym"), aerobic=5.0),
    ]
    report = dd.weekly_report(activities, date(2026, 10, 12))
    assert report == {
        "start": "2026-10-05",
        "end": "2026-10-11",
        "km": 25,
        "moving": 8400,
        "runs": 2,
        "hardSessions": 1,
        "averageHr": 153,
        "focus": "Hold løbemængden stabil, og giv kvalitetspassene rolige dage omkring sig.",
    }


def test_weekly_report_has_focus_for_empty_and_overloaded_weeks():
    empty = dd.weekly_report([], date(2026, 10, 12))
    assert empty["km"] == 0 and empty["hardSessions"] == 0
    assert "kontinuitet" in empty["focus"]
    overdone = dd.weekly_report([
        dict(_run(f"2026-10-0{day}", distance=10000), aerobic=4)
        for day in (5, 7, 9)
    ], date(2026, 10, 12))
    assert overdone["hardSessions"] == 3
    assert "højst to hårde pas" in overdone["focus"]


def test_plan_view_statuses():
    today = date(2026, 10, 15)  # Thursday
    plan = [
        {"date": "2026-10-12", "type": "Styrke", "title": "Styrke", "hard": False},
        {"date": "2026-10-13", "type": "Intervaller", "title": "6x800", "hard": True},
        {"date": "2026-10-14", "type": "Rolig", "title": "Rolig 10", "hard": False},
        {"date": "2026-10-15", "type": "Tærskel", "title": "3x8", "hard": True},
        {"date": "2026-10-16", "type": "Rolig", "title": "Rolig 8", "hard": False},
        {"date": "2026-10-20", "type": "Intervaller", "title": "5x1000", "hard": True},
        {"date": "2026-11-21", "type": "Test", "title": "5 km test", "hard": True},
        {"bad": "row"},
    ]
    activities = [_run("2026-10-14", hr=152.0), _run("2026-10-11", hr=130.0), _run("2026-10-17", hr=130.0)]
    view = dd.plan_view(plan, activities, today)
    assert view["available"] and view["count"] == 7
    this_week = {row["date"]: row for row in view["weeks"][0]["sessions"]}
    assert this_week["2026-10-12"]["status"] == "optional"
    assert this_week["2026-10-13"]["status"] == "missed"
    assert this_week["2026-10-14"]["status"] == "too_hard"
    assert this_week["2026-10-14"]["runs"]["averageHr"] == 152
    assert this_week["2026-10-15"]["status"] == "today"
    assert this_week["2026-10-16"]["status"] == "planned"
    assert this_week["2026-10-17"]["status"] == "extra"
    assert "2026-10-11" not in this_week  # previous week
    assert [row["date"] for row in view["weeks"][1]["sessions"]] == ["2026-10-20"]
    assert view["nextHard"]["date"] == "2026-10-15"
    assert next(m for m in view["milestones"] if m["type"] in {"Test", "Løb"})["daysLeft"] == 37


def test_plan_view_easy_run_ok_and_missing_plan():
    view = dd.plan_view([{"date": "2026-10-14", "type": "Rolig", "title": "R", "hard": False}],
                        [_run("2026-10-14", hr=141.0)], date(2026, 10, 15))
    assert view["weeks"][0]["sessions"][0]["status"] == "completed"
    assert dd.plan_view(None, [], date(2026, 10, 15)) == {"available": False, "weeks": []}


def test_daily_recommendation_levels():
    hrv_ok = {"lastNight": 108, "baselineLow": 99, "baselineHigh": 135, "lowUpper": 91, "statusKey": "BALANCED", "status": "Balanceret"}
    green = dd.daily_recommendation({"score": 75, "level": "Høj"}, hrv_ok, 80)
    assert green["level"] == "green" and green["title"] == "Klar til i dag?"
    amber = dd.daily_recommendation({"score": 37, "level": "Lav"}, hrv_ok, 77)
    assert amber["level"] == "amber"
    assert [reason["text"] for reason in amber["reasons"]] == [
        "Readiness 37 (Lav)", "HRV 108 ms · baseline 99–135 (Balanceret)", "Body Battery 77 (dagens top)"]
    hrv_low = dict(hrv_ok, lastNight=85, statusKey="LOW")
    red = dd.daily_recommendation({"score": 45}, hrv_low, 30)
    assert red["level"] == "red"
    assert dd.daily_recommendation({"score": 20}, None, None)["level"] == "red"
    assert dd.daily_recommendation(None, None, None) is None


def test_daily_recommendation_includes_sleep_in_traffic_light():
    hrv_ok = {"lastNight": 108, "statusKey": "BALANCED"}
    amber = dd.daily_recommendation({"score": 75}, hrv_ok, 80, sleep_score=55)
    assert amber["level"] == "amber"
    assert amber["reasons"][-1] == {
        "factor": "Søvn", "value": 55, "level": 2, "text": "Søvnscore 55"}
    red = dd.daily_recommendation({"score": 75}, hrv_ok, 80, sleep_score=30)
    assert red["level"] == "red"
