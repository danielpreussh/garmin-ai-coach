import json

import pytest

from garmin_mcp import dashboard
from garmin_mcp.dashboard_data import (
    compare_races,
    leg_activity_row,
    leg_rate,
    match_race_legs,
    normalize_race,
    race_type,
    races_view,
)

R2025 = {"race": "IRONMAN Copenhagen", "date": "2025-08-17", "age_group": "M30-34", "finish": "9:42:43",
         "points": 4045, "swim_s": 3878, "bike_s": 17271, "run_s": 13319}
R2026 = {"race": "IRONMAN Copenhagen", "date": "2026-08-16", "age_group": "M30-34", "finish": "8:55:38",
         "points": 4499, "swim_s": 3809, "bike_s": 15813, "run_s": 11929}


def test_transitions_are_finish_minus_legs():
    a, b = normalize_race(R2025), normalize_race(R2026)
    assert a["finish"] == 34963 and a["transitions"] == {"seconds": 495, "display": "8:15"}
    assert b["finish"] == 32138 and b["transitions"] == {"seconds": 587, "display": "9:47"}
    assert a["type"] == "ironman" and a["complete"]
    assert b["splits"]["bike"]["display"] == "4:23:33" and a["splits"]["swim"]["display"] == "1:04:38"


def test_paces_and_speeds():
    b = normalize_race(R2026)
    assert b["splits"]["swim"]["rate"]["display"] == "1:40 /100 m"
    assert b["splits"]["bike"]["rate"]["display"] == "41,0 km/h"
    assert b["splits"]["run"]["rate"]["display"] == "4:43 /km"
    assert normalize_race(R2025)["splits"]["bike"]["rate"]["display"] == "37,5 km/h"
    assert leg_rate("run", None, 1000) is None and leg_rate("swim", 100, None) is None


def test_comparison_deltas_and_shares():
    c = compare_races(normalize_race(R2025), normalize_race(R2026))
    assert c["finishDelta"] == -2825 and c["pointsDelta"] == 454 and c["complete"]
    deltas = {leg["key"]: leg["delta"] for leg in c["legs"]}
    assert deltas == {"swim": -69, "bike": -1458, "run": -1390, "transitions": 92}
    assert sum(deltas.values()) == c["finishDelta"]
    shares = {leg["key"]: leg["share"] for leg in c["legs"]}
    assert shares["bike"] == pytest.approx(0.5161, abs=1e-4) and shares["transitions"] < 0
    assert sum(shares.values()) == pytest.approx(1, abs=1e-3)


def test_races_view_latest_vs_previous_same_race():
    other = {"race": "Aalborg Halvmaraton", "date": "2026-04-19", "finish": "1:25:41"}
    view = races_view([R2026, other, R2025])
    assert [r["date"] for r in view["races"]] == ["2026-08-16", "2026-04-19", "2025-08-17"]
    assert view["latestId"] == "2026-08-16-ironman-copenhagen"
    assert view["previousId"] == "2025-08-17-ironman-copenhagen"
    assert view["comparison"]["finishDelta"] == -2825


def test_optional_splits_and_other_race_types():
    half = normalize_race({"race": "Aalborg Halvmaraton", "date": "2026-04-19", "finish": "1:25:41"})
    assert half["type"] == "half" and half["splits"] == {} and half["transitions"] is None and not half["complete"]
    partial = normalize_race({"race": "Challenge X", "type": "70.3", "date": "2026-06-01", "finish": "4:10:00", "bike": "2:10:00"})
    assert partial["splits"]["bike"]["rate"]["display"] == "41,5 km/h" and partial["transitions"] is None
    explicit = normalize_race({**R2026, "transitions_s": 600})
    assert explicit["transitions"]["seconds"] == 600
    assert race_type({"race": "IRONMAN 70.3 Elsinore"}) == "70.3"
    assert races_view([{"race": "x"}, {"date": "2026-01-01"}, "junk"])["count"] == 0
    single = races_view([R2026])
    assert single["comparison"] is None and single["previousId"] is None


def test_leg_matching_prefers_power_then_duration():
    rows = [
        leg_activity_row({"activityId": 1, "activityName": "Cykling", "activityTypeDTO": {"typeKey": "cycling"},
                          "summaryDTO": {"duration": 15835, "averageHR": 149}}, "Multisport"),
        leg_activity_row({"activityId": 2, "activityName": "Cykling på vej", "activityType": {"typeKey": "road_biking"},
                          "duration": 15799, "averageHR": 149, "avgPower": 302, "normPower": 315}),
        leg_activity_row({"activityId": 3, "activityType": {"typeKey": "running"}, "duration": 11947, "averageHR": 148}),
        leg_activity_row({"activityId": 4, "activityType": {"typeKey": "open_water_swimming"}, "duration": 3794}),
    ]
    legs = match_race_legs(rows)
    assert legs["bike"]["id"] == 2 and legs["bike"]["normPower"] == 315
    assert legs["run"]["id"] == 3 and legs["swim"]["id"] == 4
    assert rows[0]["name"] == "Multisport · Cykling"
    assert match_race_legs(rows, {"bike": 1})["bike"]["id"] == 1
    assert match_race_legs([]) == {}


def test_load_races_env_and_missing(tmp_path, monkeypatch):
    path = tmp_path / "races.json"
    path.write_text(json.dumps([R2025, R2026]), encoding="utf-8")
    monkeypatch.setenv("RACES_PATH", str(path))
    assert len(dashboard.load_races()) == 2
    path.write_text(json.dumps({"races": [R2026]}), encoding="utf-8")
    assert len(dashboard.load_races()) == 1
    path.write_text("not json", encoding="utf-8")
    assert dashboard.load_races() == []
    monkeypatch.setenv("RACES_PATH", str(tmp_path / "missing.json"))
    assert dashboard.load_races() == []




def test_placeholder_dates_do_not_autolink_and_runs_only():
    from garmin_mcp.dashboard_data import normalize_race
    gf = normalize_race({"race": "Copenhagen Gran Fondo", "type": "tt", "date": "2015-01-01", "date_label": "2015", "finish_label": "–"})
    assert gf["autoLink"] is False
    mar = normalize_race({"race": "København Marathon", "date": "2026-05-10", "finish": "2:59:36"})
    assert mar["autoLink"] is True and mar["legs"] == ["run"]


def test_race_day_legs_filters_legs_and_skips_placeholder(monkeypatch):
    from garmin_mcp import dashboard

    class Client:
        calls = 0

        def get_activities_by_date(self, a, b):
            Client.calls += 1
            return [{"activityId": 1, "activityType": {"typeKey": "road_biking"}, "duration": 12000, "distance": 100000},
                    {"activityId": 2, "activityType": {"typeKey": "running"}, "duration": 10776, "distance": 42740}]

    c = Client()
    legs = dashboard.race_day_legs(c, "2026-05-10", {}, [5], ["run"], True)
    assert set(legs) == {"run"} and legs["run"]["id"] == 2
    assert dashboard.race_day_legs(c, "2015-01-01", {}, [5], ["bike"], False) == {}
    assert Client.calls == 1
