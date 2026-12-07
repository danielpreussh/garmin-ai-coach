import json

from garmin_mcp import dashboard


def test_load_plan_from_plan_path(tmp_path, monkeypatch):
    path = tmp_path / "plan.json"
    path.write_text(json.dumps([{"date": "2026-10-13", "type": "Intervaller", "title": "6x800", "hard": True}]), encoding="utf-8")
    monkeypatch.setenv("PLAN_PATH", str(path))
    assert dashboard.load_plan()[0]["type"] == "Intervaller"
    path.write_text(json.dumps({"sessions": [{"date": "2026-10-14"}]}), encoding="utf-8")
    assert dashboard.load_plan() == [{"date": "2026-10-14"}]
    path.write_text("{not json", encoding="utf-8")
    assert dashboard.load_plan() is None
    monkeypatch.setenv("PLAN_PATH", str(tmp_path / "missing.json"))
    assert dashboard.load_plan() is None
    payload = dashboard.with_plan({"date": "2026-10-10", "activities": []})
    assert payload["plan"]["available"] is False


from datetime import date
from pathlib import Path

from garmin_mcp import dashboard_data as dd

PLAN = [
    {"date": "2026-10-12", "week": 1, "type": "Styrke", "title": "Styrke", "hard": False},
    {"date": "2026-10-13", "week": 1, "type": "Intervaller", "title": "6×800", "hard": True,
     "main": ["6×800 m @ 3:28/km, 90 s jog mellem"], "target_pace_s": [208, 208], "purpose": "Fart.", "prep_tips": ["Bane"]},
    {"date": "2026-10-14", "week": 1, "type": "Rolig", "title": "Rolig 10", "hard": False, "est_distance_km": 10.0},
    {"date": "2026-10-19", "week": 2, "type": "Styrke", "title": "Styrke", "hard": False},
    {"date": "2026-10-20", "week": 2, "type": "Intervaller", "title": "5×1000", "hard": True, "est_distance_km": 11.2},
    {"date": "2026-12-19", "week": 10, "type": "Løb", "title": "5 km", "hard": True},
]


def test_current_week_before_during_after_plan():
    assert dd.current_plan_week(PLAN, date(2026, 10, 10)) == 1      # before the plan: week 1
    assert dd.current_plan_week(PLAN, date(2026, 10, 15)) == 1
    assert dd.current_plan_week(PLAN, date(2026, 10, 19)) == 2      # Monday of week 2
    assert dd.current_plan_week(PLAN, date(2026, 10, 25)) == 2      # Sunday of week 2
    assert dd.current_plan_week(PLAN, date(2026, 11, 3)) == 10      # gap in this sample: next week with sessions
    assert dd.current_plan_week(PLAN, date(2027, 1, 5)) == 10       # after the plan: last week
    assert dd.current_plan_week([], date(2026, 10, 10)) is None


def test_next_session_skips_rest_and_done_today():
    view = dd.plan_view(PLAN, [], date(2026, 10, 10))
    assert view["next"] == "2026-10-13"                              # Monday strength day is skipped
    assert view["currentWeek"] == 1
    # Today's session not logged yet -> it is next.
    assert dd.plan_view(PLAN, [], date(2026, 10, 13))["next"] == "2026-10-13"
    # Logged run today -> move on to the next run session.
    run = {"id": 7, "date": "2026-10-13", "sport": "run", "distance": 10500, "moving": 2700, "averageHr": 160}
    view = dd.plan_view(PLAN, [run], date(2026, 10, 13))
    assert view["next"] == "2026-10-14"
    session = next(row for row in view["sessions"] if row["date"] == "2026-10-13")
    assert session["status"] == "completed" and session["runIds"] == [7]
    assert dd.plan_view(PLAN, [], date(2026, 12, 20))["next"] is None


def test_full_plan_keeps_details_and_groups_weeks():
    view = dd.plan_view(PLAN, [], date(2026, 10, 10))
    assert len(view["sessions"]) == len(PLAN)
    detail = next(row for row in view["sessions"] if row["date"] == "2026-10-13")
    assert detail["main"] == ["6×800 m @ 3:28/km, 90 s jog mellem"]
    assert detail["target_pace_s"] == [208, 208] and detail["purpose"] == "Fart." and detail["status"] == "planned"
    weeks = {week["week"]: week for week in view["planWeeks"]}
    assert sorted(weeks) == [1, 2, 10]
    assert weeks[1]["start"] == "2026-10-12" and weeks[1]["end"] == "2026-10-18"
    assert weeks[2]["km"] == 11.2 and weeks[2]["hard"] == 1
    assert view["weeks"][0]["label"] == "Denne uge"                  # old shape still there




def test_repeat_sessions_compared_via_plan_titles():
    from garmin_mcp.dashboard import _attach_plan_comparisons
    acts = [{"id": 1, "sport": "run", "name": "Aalborg Løb", "date": "2026-10-01", "start": "2026-10-01T07:00", "pace": 300, "averageHr": 160},
            {"id": 2, "sport": "run", "name": "Aalborg Løb", "date": "2026-10-08", "start": "2026-10-08T07:00", "pace": 295, "averageHr": 158}]
    sessions = [{"title": "Intervaller: 5×1000 m @3:28", "runIds": [1]}, {"title": "Intervaller: 5×1000 m @3:24", "runIds": [2]}]
    _attach_plan_comparisons(acts, sessions)
    assert acts[1]["similarSession"]["previousDate"] == "2026-10-01"
    assert acts[1]["similarSession"]["paceDelta"] == -5
    assert "similarSession" not in acts[0]
