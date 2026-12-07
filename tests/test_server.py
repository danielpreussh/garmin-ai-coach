from datetime import UTC, datetime

import pytest

from garmin_mcp import server as garmin_mcp


class FakeGarmin:
    """Small fake for checking tool forwarding without contacting Garmin."""

    def __init__(self):
        self.calls = []

    def login(self, tokenstore=None):
        self.tokenstore = tokenstore

    def get_user_summary(self, cdate):
        self.calls.append(("summary", cdate))
        return {"calendarDate": cdate}

    def get_activities(self, start=0, limit=20):
        self.calls.append(("activities", start, limit))
        return []


def setup_function():
    """Clear the cached authenticated client between tests."""
    garmin_mcp._load_client.cache_clear()


def test_summary_authenticates_from_tokenstore_and_defaults_to_today(monkeypatch):
    """Authenticate from the configured token store and default to today's date."""
    fake = FakeGarmin()

    class FixedDateTime:
        @staticmethod
        def now():
            return datetime(2026, 10, 9, tzinfo=UTC)

    monkeypatch.setattr(garmin_mcp, "Garmin", lambda: fake)
    monkeypatch.setenv("GARMINTOKENS", "C:\\private\\garmin-tokens")
    monkeypatch.setattr(garmin_mcp, "datetime", FixedDateTime)

    assert garmin_mcp.garmin_daily_summary() == {"calendarDate": "2026-10-09"}
    assert fake.tokenstore == "C:\\private\\garmin-tokens"
    assert fake.calls == [("summary", "2026-10-09")]


def test_activity_tool_caps_results_and_validates_inputs(monkeypatch):
    """Forward bounded activity requests and reject unsafe arguments."""
    fake = FakeGarmin()
    monkeypatch.setattr(garmin_mcp, "_get_client", lambda: fake)

    assert garmin_mcp.garmin_activities(start=5, limit=20) == []
    assert fake.calls == [("activities", 5, 20)]
    with pytest.raises(ValueError, match="limit must be an integer between 1 and 20"):
        garmin_mcp.garmin_activities(limit=21)
    with pytest.raises(ValueError, match="start must be a non-negative integer"):
        garmin_mcp.garmin_activities(start=-1)
