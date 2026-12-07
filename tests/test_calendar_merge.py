from datetime import date

from garmin_mcp import analysis_api as api
from garmin_mcp import dashboard_data as dd


def _event(day, title):
    return {"id": day, "summary": title, "start": {"date": day}}


def test_easy_run_with_stigningslob_is_not_a_test():
    session = api._calendar_session(_event("2026-10-13", "🏃 Rolig: 6-8 km + stigningsløb"))
    assert session["type"] == "Rolig" and not session["hard"]
    assert api._calendar_session(_event("2026-11-21", "🏃 Test: 5 km tidsprøve"))["type"] == "Test"
    assert api._calendar_session(_event("2026-12-19", "🏃 Løb: 5 km mål"))["type"] == "Løb"


def test_calendar_plan_always_has_weeks_with_start():
    snapshot = [{"date": "2026-10-14", "week": 1, "type": "Intervaller", "hard": True, "work_km": 4.8, "shoe": "x"}]
    sessions = [api._calendar_session(_event(d, t)) for d, t in (
        ("2026-10-13", "🏃 Rolig: 6-8 km + stigningsløb"),
        ("2026-10-14", "🏃 Intervaller: 6×800 m @3:28"),
        ("2026-10-21", "🏃 Tærskel: 3×10 min"),
    )]
    merged = api.merge_with_snapshot(sessions, snapshot)
    assert [s["week"] for s in merged] == [1, 1, 2]
    assert merged[1]["shoe"] == "x" and merged[1]["work_km"] == 4.8
    plan = dd.plan_view(merged, [], date(2026, 10, 12))
    assert plan["planWeeks"] and all(w["start"] and w["end"] for w in plan["planWeeks"])
    assert plan["currentWeek"] in [w["week"] for w in plan["planWeeks"]]
    # no snapshot weeks at all: still numbered from the first calendar week
    bare = api.merge_with_snapshot(sessions, [])
    assert [s["week"] for s in bare] == [1, 1, 2]


def test_milestones_only_key_sessions():
    rows = [{"date": f"2026-10-{d:02d}", "type": "Rolig", "hard": False, "title": "Rolig"} for d in range(13, 31)]
    rows += [{"date": "2026-11-21", "type": "Test", "hard": True, "title": "Test"},
             {"date": "2026-12-19", "type": "Løb", "hard": True, "title": "Løb"}]
    rows += [{"date": f"2026-11-{d:02d}", "type": "Tærskel", "hard": True, "title": f"T{d}", "work_km": d / 2}
             for d in range(1, 11)]
    stones = dd.plan_milestones(rows, date(2026, 10, 12))
    assert len(stones) == 6
    assert all(s["type"] != "Rolig" for s in stones)
    assert {"Test", "Løb"} <= {s["type"] for s in stones}
    assert [s["date"] for s in stones] == sorted(s["date"] for s in stones)


def test_non_training_events_are_excluded():
    assert api._calendar_session(_event("2026-10-14", "Jobsamtale STORM Advokatfirma kl. 10")) is None
    assert api._calendar_session(_event("2026-10-14", "Tandlæge")) is None
    assert dd.is_training_title("🏃 Intervaller: 6×800 m @3:28")
    assert dd.is_training_title("Rolig 8 km + stigningsløb")
    assert dd.is_training_title("💪 Styrke")
    snapshot = [{"date": "2026-10-14", "week": 1, "type": "Intervaller", "hard": True, "title": "🏃 Intervaller: 6×800 m @3:28"}]
    rogue = {"date": "2026-10-14", "type": "Rolig", "title": "Jobsamtale STORM Advokatfirma", "hard": False}
    real = api._calendar_session(_event("2026-10-14", "🏃 Intervaller: 6×800 m @3:28"))
    merged = api.merge_with_snapshot([rogue, real], snapshot)
    assert [s["title"] for s in merged] == ["🏃 Intervaller: 6×800 m @3:28"]


def test_skipped_session_is_rest_not_interval():
    s = api._calendar_session(_event("2026-10-14", "🛌 Hvile: sprunget over (intervaller flyttet til torsdag)"))
    assert s["type"] == "Hvile" and not s["hard"]
