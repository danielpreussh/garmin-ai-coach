"""Local Epix export, with a fake Garmin client."""

import json
from datetime import date

from garmin_mcp.export_epix import export, slim


def test_slim_drops_identity_and_long_nested_samples():
    """Account ids and sample arrays go. A long list of days stays, and so do HRV readings."""
    cleaned = slim(
        [
            {
                "calendarDate": "2026-10-09",
                "userProfilePk": 119321526,
                "ownerFullName": "skal ikke med",
                "serialNumber": "SECRET",
                "startLatitude": 57.0,
                "note": None,
                "samples": list(range(60)),
            }
            for _index in range(50)
        ]
    )
    readings = slim({"userProfilePk": 119321526, "hrvReadings": [{"hrvValue": 100}] * 50})
    assert len(cleaned) == 50
    assert cleaned[0]["calendarDate"] == "2026-10-09"
    assert cleaned[0]["note"] is None
    assert "samples" not in cleaned[0]
    assert len(readings["hrvReadings"]) == 50
    blob = json.dumps({"rows": cleaned, "readings": readings})
    assert "119321526" not in blob
    assert "SECRET" not in blob
    assert "skal ikke med" not in blob


def test_export_writes_hrv_and_resumes_nights(tmp_path):
    """Daily HRV is saved at once, and a second run does not download the same night again."""
    client = _Client()
    today = date(2026, 10, 9)
    first = export(client, tmp_path, today=today, log=lambda _message: None)
    assert first["hrv"]["summaries"] == 1
    assert first["hrv"]["first"] == "2026-10-09"
    assert first["hrv"]["readings"] == 2
    assert first["watch"]["name"] == "EPIX PRO - 47 mm"
    assert client.night_calls == 1
    assert client.range_calls == 2

    daily = json.loads((tmp_path / "hrv_daily.json").read_text(encoding="utf-8"))
    assert daily[0]["lastNightAvg"] == 108
    assert daily[0]["baselineLow"] == 98
    assert daily[0]["fiveMinHigh"] == 142
    nights = (tmp_path / "hrv_nights.jsonl").read_text(encoding="utf-8").strip().splitlines()
    assert len(nights) == 1
    assert json.loads(nights[0])["readings"][0] == {"t": "2026-10-09 02:00:00", "v": 101}

    export(client, tmp_path, today=today, log=lambda _message: None)
    assert client.night_calls == 1
    blob = "\n".join(path.read_text(encoding="utf-8") for path in tmp_path.iterdir() if path.is_file())
    assert "119321526" not in blob
    assert "SECRET" not in blob


class _Client:
    """Range data for one night, then an empty older window."""

    def __init__(self):
        self.range_calls = 0
        self.night_calls = 0

    def get_devices(self):
        return [
            {"applicationKey": "edge1030", "productDisplayName": "Edge 1030", "deviceId": 1, "serialNumber": "SECRET"},
            {
                "applicationKey": "epixGen2Pro47mm",
                "productDisplayName": "EPIX PRO - 47 mm",
                "deviceId": 3446159337,
                "serialNumber": "SECRET",
            },
        ]

    def get_hrv_data_range(self, start, end):
        self.range_calls += 1
        if end != "2026-10-09":
            return {"userProfilePk": 119321526, "hrvSummaries": []}
        return {
            "userProfilePk": 119321526,
            "hrvSummaries": [
                {
                    "calendarDate": "2026-10-09",
                    "lastNightAvg": 108,
                    "weeklyAvg": 115,
                    "lastNight5MinHigh": 142,
                    "status": "BALANCED",
                    "feedbackPhrase": "HRV_BALANCED_2",
                    "baseline": {
                        "lowUpper": 91,
                        "balancedLow": 98,
                        "balancedUpper": 135,
                        "markerValue": 0.48,
                    },
                },
                {"calendarDate": "2026-10-08", "userProfilePk": 119321526},
            ],
        }

    def get_hrv_data(self, day):
        self.night_calls += 1
        return {
            "userProfilePk": 119321526,
            "hrvReadings": [
                {"hrvValue": 101, "readingTimeLocal": day + " 02:00:00"},
                {"hrvValue": 110, "readingTimeLocal": day + " 02:05:00"},
            ],
        }

    def __getattr__(self, name):
        def method(*_args, **_kwargs):
            return []

        return method
