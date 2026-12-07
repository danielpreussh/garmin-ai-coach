from datetime import date

import pytest

from garmin_mcp import compact


def test_pace_and_clock():
    assert compact.pace(1000 / 210) == "3:30"
    assert compact.pace(0) is None
    assert compact.pace(None) is None
    assert compact.pace_from(5000, 1050) == "3:30"
    assert compact.clock(65) == "1:05"
    assert compact.clock(3725) == "1:02:05"
    assert compact.clock(None) is None


def test_date_range_validation():
    assert compact.date_range("2026-10-01", "2026-10-10", 31) == ("2026-10-01", "2026-10-10")
    assert compact.date_range("2026-10-01", None, 31) == ("2026-10-01", "2026-10-01")
    with pytest.raises(ValueError):
        compact.date_range("2026-10-10", "2026-10-01", 31)
    with pytest.raises(ValueError):
        compact.date_range("2026-01-01", "2026-10-01", 31)
    with pytest.raises(ValueError):
        compact.parse_date("10/10/2026")
    assert isinstance(compact.parse_date(None), date)


def test_activity_type_validation():
    assert compact.validate_activity_type("trail_running") == "trail_running"
    assert compact.validate_activity_type(None) is None
    with pytest.raises(ValueError):
        compact.validate_activity_type("running&x=1")


def test_compact_hrv_drops_readings_and_ids():
    payload = {
        "userProfilePk": 123,
        "hrvSummary": {
            "calendarDate": "2026-10-10",
            "weeklyAvg": 113,
            "lastNightAvg": 108,
            "lastNight5MinHigh": 152,
            "baseline": {"lowUpper": 91, "balancedLow": 99, "balancedUpper": 135},
            "status": "BALANCED",
        },
        "hrvReadings": [{"hrvValue": 100}, {"hrvValue": 120}, {"hrvValue": None}],
        "sleepStartTimestampLocal": "2026-10-10T00:27:25.0",
    }
    history = {"hrvSummaries": [{"calendarDate": "2026-10-09", "lastNightAvg": 108, "weeklyAvg": 115}]}
    result = compact.compact_hrv(payload, history)
    assert result["lastNightAvg"] == 108
    assert (result["baselineLow"], result["baselineHigh"]) == (99, 135)
    assert result["readings"] == {"count": 2, "min": 100, "max": 120}
    assert result["sleepStart"] == "2026-10-10T00:27"
    assert result["history"][0]["date"] == "2026-10-09"
    assert "123" not in str(result)
    assert compact.compact_hrv({}) is None


def test_compact_readiness_prefers_morning_entry_from_list():
    rows = [
        {"score": 51, "timestampLocal": "2026-10-10T00:55:05.0", "inputContext": "UPDATE_REALTIME_VARIABLES"},
        {"score": 37, "timestampLocal": "2026-10-10T08:10:30.0", "inputContext": "AFTER_WAKEUP_RESET",
         "hrvFactorPercent": 100, "hrvFactorFeedback": "VERY_GOOD", "userProfilePK": 9},
    ]
    result = compact.compact_readiness(rows)
    assert result["score"] == 37
    assert result["factors"]["hrv"] == {"percent": 100, "feedback": "VERY_GOOD"}
    assert "userProfilePK" not in result
    assert compact.compact_readiness([]) is None
    assert compact.compact_readiness({}) is None


def test_compact_training_status_picks_primary_device():
    payload = {
        "userId": 1,
        "mostRecentVO2Max": {"generic": {"calendarDate": "2026-10-09", "vo2MaxPreciseValue": 57.1}},
        "mostRecentTrainingLoadBalance": {"metricsTrainingLoadBalanceDTOMap": {"7": {
            "monthlyLoadAerobicLow": 433.7, "monthlyLoadAerobicLowTargetMin": 544,
            "trainingBalanceFeedbackPhrase": "AEROBIC_LOW_SHORTAGE", "primaryTrainingDevice": True}}},
        "mostRecentTrainingStatus": {"latestTrainingStatusData": {
            "1": {"trainingStatusFeedbackPhrase": "OTHER", "primaryTrainingDevice": False},
            "7": {"trainingStatusFeedbackPhrase": "UNPRODUCTIVE_2", "primaryTrainingDevice": True,
                  "acuteTrainingLoadDTO": {"dailyTrainingLoadAcute": 556, "dailyTrainingLoadChronic": 427,
                                           "dailyAcuteChronicWorkloadRatio": 1.3}}}},
    }
    result = compact.compact_training_status(payload)
    assert result["status"] == "UNPRODUCTIVE_2"
    assert result["load"]["acute"] == 556 and result["load"]["acwr"] == 1.3
    assert result["loadFocus"]["aerobicLow"] == {"load": 434, "targetMin": 544, "targetMax": None}
    assert result["vo2max"]["running"] == 57.1


def test_compact_body_battery():
    payload = [{
        "date": "2026-10-09", "charged": 63, "drained": 84,
        "bodyBatteryValuesArray": [[1, 31], [2, 90], [3, None], [4, 8]],
        "bodyBatteryActivityEvent": [{"eventType": "ACTIVITY", "eventStartTimeGmt": "2026-10-09T09:09:58.0",
                                      "timezoneOffset": 7200000, "durationInMilliseconds": 3420000,
                                      "bodyBatteryImpact": -15, "shortFeedback": "X"}],
    }]
    (day,) = compact.compact_body_battery(payload)
    assert (day["high"], day["low"], day["first"], day["latest"]) == (90, 8, 31, 8)
    assert day["events"][0] == {"type": "ACTIVITY", "start": "2026-10-09T11:09", "minutes": 57,
                                "impact": -15, "feedback": "X"}
    assert compact.compact_body_battery(None) == []


def test_compact_sleep():
    payload = {
        "dailySleepDTO": {
            "calendarDate": "2026-10-10", "sleepTimeSeconds": 24540, "deepSleepSeconds": 3840,
            "sleepStartTimestampLocal": 1791592045000,
            "sleepScores": {"overall": {"value": 66, "qualifierKey": "FAIR"}, "remPercentage": {"value": 13}},
        },
        "avgOvernightHrv": 108.0, "hrvStatus": "BALANCED", "restingHeartRate": 42, "bodyBatteryChange": 65,
        "sleepLevels": [{}] * 500,
    }
    result = compact.compact_sleep(payload)
    assert result["score"] == 66 and result["sleep"] == "6:49:00"
    assert result["start"] == "2026-10-10T00:27"
    assert result["stages"]["remPct"] == 13
    assert result["avgOvernightHrv"] == 108.0 and result["restingHeartRate"] == 42
    assert "sleepLevels" not in result
    assert compact.compact_sleep({}) is None


def test_compact_activity_row_drops_owner_and_gps():
    raw = {"activityId": 5, "activityName": "Run", "activityType": {"typeKey": "running"},
           "startTimeLocal": "2026-10-08 17:12:00", "distance": 5010.0, "duration": 1121.0,
           "averageSpeed": 4.469, "averageHR": 168.0, "ownerFullName": "X", "startLatitude": 57.0,
           "hrTimeInZone_5": 646.2}
    row = compact.compact_activity_row(raw)
    assert row["distanceKm"] == 5.01 and row["pace"] == "3:44" and row["start"] == "2026-10-08T17:12"
    assert row["hrZoneSeconds"] == [None, None, None, None, 646]
    assert "ownerFullName" not in row and "startLatitude" not in row


def test_compact_activity_details_laps():
    activity = {"activityId": 9, "activityName": "Run", "activityTypeDTO": {"typeKey": "running"},
                "summaryDTO": {"distance": 2000.0, "duration": 480.0, "averageSpeed": 4.1667,
                               "startLatitude": 57.0}}
    splits = {"lapDTOs": [{"lapIndex": 1, "distance": 1000.0, "duration": 210.0, "averageSpeed": 4.7619,
                           "averageHR": 175.0, "averageRunCadence": 180.4, "elevationGain": 3.2}]}
    zones = [{"zoneNumber": 5, "secsInZone": 120.4, "zoneLowBoundary": 172}]
    result = compact.compact_activity_details(activity, splits, zones)
    assert result["summary"]["pace"] == "4:00"
    assert result["laps"][0]["pace"] == "3:30"
    assert result["laps"][0]["paceSecondsPerKm"] == 210.0
    assert result["laps"][0]["cadence"] == 180
    assert result["hrZones"] == [{"zone": 5, "fromBpm": 172, "seconds": 120, "time": "2:00"}]
    assert "startLatitude" not in str(result)


def _details(rows):
    keys = ["sumDistance", "sumDuration", "directHeartRate", "directDoubleCadence", "directElevation"]
    return {
        "metricDescriptors": [{"metricsIndex": index, "key": key} for index, key in enumerate(keys)],
        "activityDetailMetrics": [{"metrics": list(row)} for row in rows],
    }


def test_km_splits_interpolates_kilometre_marks():
    # 4 m/s for 2.5 km: each km takes 250 s; the last 500 m becomes a partial split.
    rows = [(t * 4.0, float(t), 150.0 + (t >= 250) * 20, 170.0, 10.0 + (t // 100)) for t in range(0, 626)]
    splits = compact.km_splits(_details(rows))
    assert [s["distanceM"] for s in splits] == [1000, 1000, 500]
    assert [s["time"] for s in splits] == ["4:10", "4:10", "2:05"]
    assert splits[0]["pace"] == "4:10" and splits[2]["pace"] == "4:10"
    assert splits[0]["avgHr"] == 150 and splits[1]["avgHr"] == 170
    assert splits[0]["cadence"] == 170
    assert splits[0]["elevGain"] == 2 and splits[0]["elevLoss"] == 0


def test_km_splits_handles_missing_data():
    assert compact.km_splits(None) == []
    assert compact.km_splits({"metricDescriptors": []}) == []
    assert compact.km_splits(_details([(0.0, 0.0, None, None, None)])) == []


def test_hr_band_running_economy_aggregates_only_matching_effort_samples():
    details = {
        "metricDescriptors": [
            {"metricsIndex": 0, "key": "sumDistance"},
            {"metricsIndex": 1, "key": "sumDuration"},
            {"metricsIndex": 2, "key": "directHeartRate"},
        ],
        "activityDetailMetrics": [
            {"metrics": [index * 50.0, index * 10.0, 135]}
            for index in range(31)
        ],
    }
    result = compact.hr_band_running_economy(details, min_seconds=100)
    assert result["averageHr"] == 135
    assert result["distanceM"] == 1500
    assert result["paceSecondsPerKm"] == 200.0
    assert compact.hr_band_running_economy(details, min_seconds=1000) is None


def test_running_technique_metrics_average_epix_dynamics_samples():
    details = {
        "metricDescriptors": [
            {"metricsIndex": 0, "key": "directDoubleCadence"},
            {"metricsIndex": 1, "key": "directStrideLength"},
            {"metricsIndex": 2, "key": "directGroundContactTime"},
            {"metricsIndex": 3, "key": "directVerticalOscillation"},
        ],
        "activityDetailMetrics": [
            {"metrics": [174, 108, 248, 8.2]},
            {"metrics": [178, 112, 252, 8.6]},
        ],
    }
    assert compact.running_technique_metrics(details) == {
        "cadence": 176.0,
        "strideCm": 110.0,
        "groundContactMs": 250.0,
        "verticalOscillationCm": 8.4,
    }
