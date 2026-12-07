import io
import json
from urllib.error import HTTPError

import pytest

from garmin_mcp import analysis_api as api


def _http_error(body: bytes) -> HTTPError:
    return HTTPError("https://oauth2.googleapis.com/token", 400, "Bad Request", {}, io.BytesIO(body))


def test_google_error_code_is_whitelisted():
    assert api._google_error_code(_http_error(b'{"error": "invalid_grant", "error_description": "Token has been expired or revoked."}')) == "invalid_grant"
    assert api._google_error_code(_http_error(b'{"error": "something-secret-ish"}')) is None
    assert api._google_error_code(_http_error(b"not json")) is None


def test_invalid_grant_message(monkeypatch):
    for name in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET", "GOOGLE_REFRESH_TOKEN"):
        monkeypatch.setenv(name, "x")

    def boom(*_args, **_kwargs):
        raise _http_error(b'{"error": "invalid_grant"}')

    monkeypatch.setattr(api, "urlopen", boom)
    with pytest.raises(api.ApiError) as info:
        api._google_access_token()
    assert "invalid_grant" in info.value.message and info.value.status == 502


def test_analyses_fall_back_to_snapshot_mirror(tmp_path, monkeypatch):
    mirror = {"version": 1, "ciphertext": "abc", "iv": "x", "salt": "y", "iterations": 1, "aad": "dp-dashboard:analyses:v1"}
    (tmp_path / "analyses.enc.json").write_text(json.dumps(mirror), encoding="utf-8")
    monkeypatch.setattr(api, "SITE_DIR", tmp_path)

    def down():
        raise api.ApiError(502, "Could not read the encrypted analysis store from GitHub.")

    monkeypatch.setattr(api, "_ensure_data_branch", down)
    assert api._stored_analyses_doc() == mirror


def test_analyses_error_without_mirror(tmp_path, monkeypatch):
    monkeypatch.setattr(api, "SITE_DIR", tmp_path)

    def down():
        raise api.ApiError(502, "down")

    monkeypatch.setattr(api, "_ensure_data_branch", down)
    with pytest.raises(api.ApiError):
        api._stored_analyses_doc()


def test_privacy_page_is_exported_and_routed(tmp_path):
    from garmin_mcp import export_static
    assert "din-email@example.com" in export_static.PRIVACY_HTML and "Dansk" in export_static.PRIVACY_HTML
    assert "<script" not in export_static.PRIVACY_HTML


def test_body_entry_validation():
    from datetime import date
    today = date(2026, 10, 19)
    row = api._validate_body_entry({"date": "2026-09-29", "weightKg": 98.6, "smmKg": 51.6, "fatPct": 9.7, "note": "InBody"}, today)
    assert row["weightKg"] == 98.6 and row["fatPct"] == 9.7 and row["smmKg"] == 51.6 and row["note"] == "InBody" and row["id"]
    for bad in ({"date": "2026-10-20", "weightKg": 90}, {"date": "2026-10-01"}, {"date": "2026-10-01", "weightKg": 400},
                {"date": "2026-10-01", "weightKg": 90, "fatPct": 80}, {"date": "2026-10-01", "weightKg": 60, "smmKg": 70}):
        with pytest.raises(api.ApiError):
            api._validate_body_entry(bad, today)


def test_body_write_requires_token(monkeypatch):
    monkeypatch.setattr(api, "_consume_calendar_write_token", lambda token: False)
    with pytest.raises(api.ApiError) as info:
        api.update_body_log({"action": "add", "entry": {"date": "2026-09-29", "weightKg": 98.6}}, "nope")
    assert info.value.status == 401


def test_prediction5k_validation():
    row = api._validate_analysis({"activityId": 1, "date": "2026-10-19", "name": "x", "summary": "", "wentWell": "", "toImprove": "", "formImpact": "",
                                  "prediction5k": {"seconds": 1052, "low": 1040, "high": 1065, "rationale": "CS"}})
    assert row["prediction5k"] == {"seconds": 1052.0, "low": 1040.0, "high": 1065.0, "date": "2026-10-19", "rationale": "CS"}
    with pytest.raises(api.ApiError):
        api._validate_prediction({"seconds": 1052, "low": 1060, "high": 1065, "date": "2026-10-19"})
