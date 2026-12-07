import json
from datetime import date

from garmin_mcp import compact
from garmin_mcp.dashboard_data import DEFAULT_GOALS, build_goals, monthly_bests, records_view

GPS_ERROR_ID = 17611460241
AALBORG_ID = 24395996608

PRS = [
    {"sport": "run", "key": "1k", "label": "1 km", "kind": "time", "typeId": 1, "value": 158.8, "display": "2:39",
     "date": "2024-11-24", "activityId": GPS_ERROR_ID, "source": "garmin"},
    {"sport": "run", "key": "5k", "label": "5 km", "kind": "time", "typeId": 3, "value": 1106.1, "display": "18:26",
     "date": "2026-07-14", "activityId": 23593552666, "source": "garmin"},
]
OVERRIDES = {"run": {"1k": {"exclude_activity_ids": [GPS_ERROR_ID], "value": "3:10", "date": "2026-09-17",
                            "activity_id": AALBORG_ID, "note": "Garmin 2:39 var GPS-fejl"}}}


def test_parse_record_value():
    assert compact.parse_record_value("time", "3:10") == 190
    assert compact.parse_record_value("time", "1:25:41") == 5141
    assert compact.parse_record_value("distance", "43,14 km") == 43140
    assert compact.parse_record_value("power", "398 W") == 398
    assert compact.parse_record_value("time", "abc") is None


def test_apply_override_replaces_and_flags():
    rows = compact.apply_record_overrides(PRS, OVERRIDES)
    one = rows[0]
    assert one["display"] == "3:10" and one["value"] == 190
    assert one["overridden"] is True and one["source"] == "override"
    assert one["activityId"] == AALBORG_ID and one["date"] == "2026-09-17"
    assert one["garminDisplay"] == "2:39" and one["note"].startswith("Garmin 2:39")
    assert one["rate"]["display"] == "3:10 /km"
    assert "overridden" not in rows[1]
    assert PRS[0]["display"] == "2:39"  # input untouched


def test_exclude_only_override_drops_row():
    rows = compact.apply_record_overrides(PRS, {"run": {"1k": {"exclude_activity_ids": [GPS_ERROR_ID]}}})
    assert [row["key"] for row in rows] == ["5k"]


def test_load_overrides_env_and_missing(tmp_path, monkeypatch):
    path = tmp_path / "o.json"
    path.write_text(json.dumps(OVERRIDES), encoding="utf-8")
    monkeypatch.setenv("RECORD_OVERRIDES", str(path))
    loaded = compact.load_record_overrides()
    assert loaded["run"]["1k"] == {**compact.BUILTIN_RECORD_OVERRIDES["run"]["1k"], **OVERRIDES["run"]["1k"]} or loaded["run"]["1k"] == OVERRIDES["run"]["1k"]
    assert compact.excluded_activity_ids(OVERRIDES) == {GPS_ERROR_ID}
    monkeypatch.setenv("RECORD_OVERRIDES", str(tmp_path / "missing.json"))
    assert compact.load_record_overrides() == compact.BUILTIN_RECORD_OVERRIDES  # built-in 1 km fix


def test_shipped_override_file():
    data = compact.load_record_overrides(compact.DEFAULT_OVERRIDES_PATH)
    entry = data["run"]["1k"]
    assert entry["activity_id"] == AALBORG_ID and GPS_ERROR_ID in entry["exclude_activity_ids"]


def _row(activity_id, day, k1):
    return {"id": activity_id, "date": day, "type": "running", "name": "Løb", "distance": 5000, "duration": 1500,
            "moving": 1500, "elevation": 10, "power20": None, "power60": None,
            "splits": {"1k": k1, "1mi": None, "5k": None, "10k": None, "half": None, "marathon": None}}


def test_records_view_marks_override_and_excludes_activity():
    prs = compact.apply_record_overrides(PRS, OVERRIDES)
    rows = [_row(GPS_ERROR_ID, "2024-11-24", 158.8), _row(AALBORG_ID, "2026-09-17", 189.6)]
    view = records_view(prs, rows, {GPS_ERROR_ID})
    card = next(card for card in view["run"] if card["key"] == "1k")
    assert card["source"] == "override" and card["display"] == "3:10" and card["garminDisplay"] == "2:39"


def test_monthly_bests_excludes_and_groups():
    rows = [_row(GPS_ERROR_ID, "2024-11-24", 158.8), _row(1, "2024-11-21", 245.3),
            _row(2, "2026-09-01", 200.1), _row(AALBORG_ID, "2026-09-17", 189.6)]
    months = monthly_bests(rows, "1k", {GPS_ERROR_ID})
    assert [(m["month"], m["seconds"]) for m in months] == [("2024-11", 245.3), ("2026-09", 189.6)]




def test_build_goals_skips_bad_entries_and_defaults_primary():
    goals = build_goals([{"distance": "3k", "target": "9:00"}, {"distance": "10k", "target": "x"},
                         {"distance": "10k", "target": "36:00"}], date(2026, 10, 10), [], [], None)
    assert len(goals) == 1 and goals[0]["primary"] and goals[0]["goalPace"] == 216


