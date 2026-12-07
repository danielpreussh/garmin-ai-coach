from datetime import date

from garmin_mcp import compact
from garmin_mcp import dashboard_data as dd

PRS_RAW = [
    {"typeId": 1, "value": 158.827, "activityId": 17611460241, "activityName": "København Løb",
     "activityType": "running", "activityStartDateTimeLocalFormatted": "2024-11-24T09:03:14.0"},
    {"typeId": 5, "value": 5140.68, "activityId": 22579287535, "activityName": "Aalborg Løb",
     "activityStartDateTimeLocalFormatted": "2026-04-19T09:29:46.0"},
    {"typeId": 7, "value": 43141.4, "activityId": 19090552111, "activityName": "København Løb",
     "activityStartDateTimeLocalFormatted": "2025-05-11T09:37:21.0"},
    {"typeId": 11, "value": 3266.94, "activityId": 23360925636, "activityName": "Cykling",
     "activityStartDateTimeLocalFormatted": "2026-06-24T07:39:45.0"},
    {"typeId": 18, "value": 51.0, "activityId": 17413366515, "activityName": "Svøm i pool",
     "activityStartDateTimeLocalFormatted": "2024-09-03T18:05:55.0"},
    {"typeId": 12, "value": 46446.0, "activityId": 0},  # steps: not a sport record
]


def _act(activity_id, kind, distance, moving, day="2026-01-01", **extra):
    raw = {"activityId": activity_id, "activityName": f"A{activity_id}", "activityType": {"typeKey": kind},
           "startTimeLocal": f"{day} 10:00:00", "distance": distance, "duration": moving + 10,
           "movingDuration": moving, "elevationGain": extra.pop("elevation", 0)}
    raw.update(extra)
    return dd.record_activity_row(raw)


def test_compact_personal_records_names_values_and_links():
    rows = compact.compact_personal_records(PRS_RAW)
    by_type = {row["typeId"]: row for row in rows}
    assert 12 not in by_type
    assert by_type[1]["display"] == "2:39" and by_type[1]["date"] == "2024-11-24"
    assert by_type[1]["rate"]["display"] == "2:39 /km"
    assert by_type[1]["url"] == "https://connect.garmin.com/modern/activity/17611460241"
    assert by_type[5]["display"] == "1:25:41" and by_type[5]["rate"]["display"] == "4:04 /km"
    assert by_type[7]["display"] == "43.14 km" and by_type[7]["kind"] == "distance"
    assert by_type[11]["rate"]["display"] == "44,1 km/t"
    assert by_type[18]["rate"]["display"] == "0:51 /100 m"


def test_record_rate_units():
    assert compact.record_rate("run", "time", 5000, 1050)["display"] == "3:30 /km"
    assert compact.record_rate("ride", "time", 40000, 3600)["value"] == 40.0
    assert compact.record_rate("swim", "time", 1500, 1500)["display"] == "1:40 /100 m"
    assert compact.record_rate("run", "time", 0, 100) is None


def test_user_corrected_1k_record_override():
    overrides = compact.load_record_overrides()
    corrected = compact.apply_record_overrides(compact.compact_personal_records(PRS_RAW), overrides)
    one_km = next(record for record in corrected if record["sport"] == "run" and record["key"] == "1k")
    assert one_km["value"] == 190.0
    assert one_km["date"] == "2026-09-17"
    assert one_km["display"] == "3:10"
    assert one_km["source"] == "override"


def test_records_view_prefers_garmin_and_marks_fallbacks():
    prs = compact.compact_personal_records(PRS_RAW)
    activities = [
        _act(19090552111, "running", 43141.4, 12549, "2025-05-11"),
        _act(1, "running", 5000, 1200, fastestSplit_1609=330.0, fastestSplit_5000=1150.0),
        _act(2, "road_biking", 120000, 14000, elevation=900, maxAvgPower_1200=350, maxAvgPower_3600=320),
        _act(3, "virtual_ride", 40000, 4000, maxAvgPower_3600=330),
        _act(4, "lap_swimming", 2000, 2400),
        _act(5, "open_water_swimming", 3698, 3786, "2026-08-16"),
        _act(6, "open_water_swimming", 1504, 1564),
        _act(7, "open_water_swimming", 5004, 6772),
    ]
    view = dd.records_view(prs, [row for row in activities if row])
    run = {card["key"]: card for card in view["run"]}
    assert run["1k"]["source"] == "garmin" and run["1k"]["display"] == "2:39"
    assert run["longest"]["source"] == "garmin" and run["longest"]["rate"]["display"] == "4:51 /km"
    assert run["1mi"]["source"] == "beregnet" and run["1mi"]["display"] == "5:30"
    assert run["5k"]["source"] == "beregnet" and run["5k"]["display"] == "19:10"
    assert "marathon" not in run  # nothing to compute from
    ride = {card["key"]: card for card in view["ride"]}
    assert ride["40k"]["source"] == "garmin"
    assert ride["longest"]["source"] == "beregnet" and ride["longest"]["display"] == "120.00 km"
    assert ride["elevation"]["display"] == "900 m"
    assert ride["power20"]["display"] == "350 W"
    assert ride["power60"]["display"] == "330 W" and ride["power60"]["activityId"] == 3
    pool = {card["key"]: card for card in view["swim"]["pool"]}
    assert pool["100m"]["source"] == "garmin"
    assert pool["longest"]["source"] == "beregnet" and pool["longest"]["display"] == "2.00 km"
    open_water = {card["key"]: card for card in view["swim"]["open"]}
    assert open_water["ow3800"]["activityId"] == 5  # 3698 m is within 95 % of 3800 m
    assert open_water["ow3800"]["display"] == "1:04:50"
    assert open_water["ow750"]["activityId"] == 5  # fastest average pace wins
    assert open_water["owlongest"]["display"] == "5.00 km"
    assert all(card["source"] == "beregnet" for card in view["swim"]["open"])
    assert "Cykling Bedste 1 t effekt" in view["missing"]


def test_open_water_estimate_requires_distance():
    rows = [{"id": 1, "distance": 1000, "moving": 1200, "duration": 1300}]
    assert dd.open_water_estimate(rows, 1900) is None
    row, seconds = dd.open_water_estimate(rows, 750)
    assert row["id"] == 1 and seconds == 900


def test_goal_uses_official_pr_over_faster_split():
    activities = [{"date": "2026-09-01", "name": "Run", "splits": [{"label": "5 km", "seconds": 1090.0}]}]
    pr = {"seconds": 1106.1, "date": "2026-07-14", "source": "Garmin PR"}
    goal = dd.goal_progress(date(2026, 10, 10), activities, pr, [])
    assert goal["best"]["seconds"] == 1106.1 and goal["best"]["source"] == "Garmin PR"
    goal = dd.goal_progress(date(2026, 10, 10), activities, None, [])
    assert goal["best"]["seconds"] == 1090.0 and goal["best"]["source"] == "Beregnet"


def test_builtin_1k_override_without_file(tmp_path, monkeypatch):
    monkeypatch.setenv("RECORD_OVERRIDES", str(tmp_path / "missing.json"))
    overrides = compact.load_record_overrides()
    assert 17611460241 in compact.excluded_activity_ids(overrides)
    corrected = compact.apply_record_overrides(compact.compact_personal_records(PRS_RAW), overrides)
    one_km = next(r for r in corrected if r["sport"] == "run" and r["key"] == "1k")
    assert one_km["display"] == "3:10" and one_km["date"] == "2026-09-17"
