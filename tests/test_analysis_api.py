import json
from datetime import UTC, datetime

import pytest

from garmin_mcp import analysis_api as api
from garmin_mcp import export_static


def test_calendar_event_is_converted_to_session():
    session = api._calendar_session({
        "id": "event-1",
        "summary": "6x800 m intervaller",
        "description": "Opvarmning\n6 × 800 m",
        "start": {"dateTime": "2026-10-13T18:00:00+02:00"},
    })
    assert session == {
        "date": "2026-10-13",
        "type": "Intervaller",
        "title": "6x800 m intervaller",
        "hard": True,
        "event_id": "event-1",
        "description": "Opvarmning\n6 × 800 m",
        "main": ["Opvarmning", "6 × 800 m"],
    }
    assert api._calendar_session({
        "summary": "Testløb", "status": "cancelled", "start": {"date": "2026-10-13"},
    }) is None


def test_calendar_event_uses_all_day_date_and_maps_easy_run():
    session = api._calendar_session({
        "summary": "Rolig 8 km",
        "start": {"date": "2026-10-13"},
    })
    assert session["date"] == "2026-10-13"
    assert session["type"] == "Rolig"
    assert session["hard"] is False


def _five_day_calendar_events():
    return [
        {"id": "hard-1", "summary": "Intervaller", "start": {"date": "2026-10-12"}},
        {"id": "easy-1", "summary": "Rolig 8 km", "start": {"date": "2026-10-13"}},
        {"id": "easy-2", "summary": "Rolig 10 km", "start": {"date": "2026-10-14"}},
        {"id": "hard-2", "summary": "Tærskel", "start": {"date": "2026-10-15"}},
        {"id": "long", "summary": "Langtur", "start": {"date": "2026-10-16"}},
    ]


def test_calendar_update_requires_five_safe_run_days():
    events = _five_day_calendar_events()
    updates = api._validate_calendar_updates(
        [{"eventId": "hard-1", "date": "2026-10-18"}],
        events,
        datetime(2026, 10, 12, tzinfo=UTC).date(),
    )
    assert updates == [{"eventId": "hard-1", "date": "2026-10-18"}]
    with pytest.raises(api.ApiError, match="Saturday"):
        api._validate_calendar_updates(
            [{"eventId": "hard-1", "date": "2026-10-17"}],
            events,
            datetime(2026, 10, 12, tzinfo=UTC).date(),
        )
    with pytest.raises(api.ApiError, match="five separate"):
        api._validate_calendar_updates(
            [{"eventId": "hard-1", "date": "2026-10-15"}],
            events,
            datetime(2026, 10, 12, tzinfo=UTC).date(),
        )


def test_calendar_write_token_is_one_time():
    token = api._issue_calendar_write_token()
    assert api._consume_calendar_write_token(token)
    assert not api._consume_calendar_write_token(token)


def test_analysis_validation_requires_activity_identity_and_text():
    with pytest.raises(api.ApiError) as error:
        api._validate_analysis({"activityId": True, "date": "2026-10-13", "name": "Run"})
    assert error.value.status == 400
    with pytest.raises(api.ApiError):
        api._validate_analysis({"activityId": 42, "date": "13/10/2026", "name": "Run"})
    with pytest.raises(api.ApiError):
        api._validate_analysis({"activityId": 42, "date": "2026-10-13", "name": "Run", "toImprove": "x" * 8001})
    with pytest.raises(api.ApiError):
        api._validate_analysis({"activityId": 42, "date": "2026-10-13", "name": "Run", "deepDive": []})
    with pytest.raises(api.ApiError):
        api._validate_analysis({"activityId": 42, "date": "2026-10-13", "name": "Run", "goalImpact": "x" * 8001})


def test_analysis_validation_keeps_extended_fields_optional():
    old = api._validate_analysis({"activityId": 42, "date": "2026-10-13", "name": "Run"})
    assert not {"deepDive", "currentForm", "physiology", "goalImpact"} & old.keys()
    extended = api._validate_analysis({
        "activityId": 42, "date": "2026-10-13", "name": "Run",
        "deepDive": "  Jævn pacing.  ", "currentForm": "Stabil.",
        "physiology": "Moderat belastning.", "goalImpact": "Støtter 5 km-målet.",
    })
    assert extended["deepDive"] == "Jævn pacing."
    assert extended["currentForm"] == "Stabil."
    assert extended["physiology"] == "Moderat belastning."
    assert extended["goalImpact"] == "Støtter 5 km-målet."


def test_save_analysis_encrypts_and_upserts_by_activity_id(tmp_path, monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "a-long-dashboard-password")
    monkeypatch.setattr(api, "SITE_DIR", tmp_path)
    data = {"version": 1, "generatedAt": "2026-10-12T10:00:00+02:00", "dashboard": {}}
    export_static.write_site(tmp_path, data, "a-long-dashboard-password", iterations=export_static.MIN_ITERATIONS)
    existing = export_static.encrypt_json(
        {"version": 1, "analyses": [{
            "activityId": 42, "date": "2026-10-12", "name": "Old", "summary": "",
            "wentWell": "old", "toImprove": "old", "formImpact": "", "updatedAt": "old",
        }]},
        "a-long-dashboard-password",
        salt=export_static.unb64(json.loads((tmp_path / "data.enc.json").read_text())["salt"]),
        iterations=export_static.MIN_ITERATIONS,
        aad=api.ANALYSES_AAD,
    )
    monkeypatch.setattr(api, "_ensure_data_branch", lambda: "render-data")
    monkeypatch.setattr(api, "_github_get_file", lambda _path, _branch: (existing, "sha-1"))
    writes = []
    monkeypatch.setattr(api, "_github_put_file", lambda doc, _branch, sha: writes.append((doc, sha)))

    result = api.save_analysis({
        "activityId": 42,
        "date": "2026-10-13",
        "name": "6×800 m",
        "summary": "Jævnt og kontrolleret.",
        "wentWell": "God pacing.",
        "toImprove": "Roligere første gentagelse.",
        "formImpact": "VO₂max uændret; Body Battery faldt 38 point efter turen.",
        "deepDive": "Pacing var jævn gennem alle gentagelser.",
        "currentForm": "Tærskelformen er stabil.",
        "physiology": "Høj aerob belastning med god restitution.",
        "goalImpact": "Passet understøtter målet om 5 km-målet.",
    })

    saved, sha = writes[0]
    decoded = export_static.decrypt_json(saved, "a-long-dashboard-password")
    assert result["ok"] is True and result["activityId"] == 42
    assert sha == "sha-1"
    assert len(decoded["analyses"]) == 1
    assert decoded["analyses"][0]["name"] == "6×800 m"
    assert decoded["analyses"][0]["wentWell"] == "God pacing."
    assert decoded["analyses"][0]["formImpact"].startswith("VO₂max")
    assert decoded["analyses"][0]["deepDive"] == "Pacing var jævn gennem alle gentagelser."
    assert decoded["analyses"][0]["goalImpact"].endswith("5 km-målet.")


def test_calendar_plan_reflects_current_events(monkeypatch):
    monkeypatch.setattr(api, "_google_events", lambda: [{
        "id": "new-event",
        "summary": "Rolig 8 km",
        "start": {"date": datetime.now(UTC).date().isoformat()},
    }])
    monkeypatch.setattr(api.export_static, "decrypt_json", lambda _doc, _password: {
        "dashboard": {"activities": []},
    })
    monkeypatch.setattr(api, "_site_data_doc", dict)
    monkeypatch.setenv("DASHBOARD_PASSWORD", "test")
    monkeypatch.setattr(api, "_calendar_cache", {"at": 0.0, "plan": None})

    plan = api._calendar_plan()

    assert plan["available"] is True
    assert len(plan["sessions"]) == 1
    assert plan["sessions"][0]["title"] == "Rolig 8 km"


def test_highlights_and_conclusion_validated():
    import pytest
    base = {"activityId": 1, "date": "2026-10-13", "name": "x", "summary": "s", "wentWell": "w", "toImprove": "t", "formImpact": "f"}
    row = api._validate_analysis({**base, "conclusion": " Godt pas ", "highlights": [{"type": "good", "text": "A"}, {"type": "goal", "text": "B"}]})
    assert row["conclusion"] == "Godt pas" and [h["type"] for h in row["highlights"]] == ["good", "goal"]
    with pytest.raises(api.ApiError):
        api._validate_analysis({**base, "highlights": [{"type": "bad", "text": "A"}]})


def test_plan_and_strava_text_are_stored():
    from garmin_mcp.analysis_api import _validate_analysis
    out = _validate_analysis({"activityId": 1, "date": "2026-10-26", "name": "Løb", "summary": "s", "wentWell": "w",
                              "toImprove": "t", "formImpact": "f", "plan": " Hvile ", "stravaText": "Grok AI-analyse\nPlan: Hvile"})
    assert out["plan"] == "Hvile" and out["stravaText"].startswith("Grok AI-analyse")
    old = _validate_analysis({"activityId": 1, "date": "2026-10-26", "name": "Løb"})
    assert "stravaText" not in old
