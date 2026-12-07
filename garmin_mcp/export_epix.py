"""Save a local copy of the Epix Pro Gen 2 data Garmin Connect already has.

The files come from the Connect sync, not from a USB read of the watch.
Serial numbers, GPS, owner names and account ids are left out. HRV nights
can be resumed: a date already present in hrv_nights.jsonl is not fetched again.
"""

from __future__ import annotations

import csv
import json
import os
import re
import time
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable

from garminconnect.exceptions import (
    GarminConnectAuthenticationError,
    GarminConnectConnectionError,
    GarminConnectTooManyRequestsError,
)

from garmin_mcp.dashboard_data import find_epix

SPAN_DAYS = 1095
HRV_WINDOW_DAYS = 360
_DROP = object()
_STATUS_RE = re.compile(r"(?:API Error|Error|HTTP)\s*(\d{3})")
_SECRET_PARTS = (
    "userprofile",
    "owner",
    "serial",
    "latitude",
    "longitude",
    "polyline",
    "latlng",
    "imageurl",
    "profileimage",
    "token",
    "password",
    "email",
    "fullname",
    "username",
    "userid",
    "profilepk",
    "socialprofile",
    "displayname",
)


def _secret(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SECRET_PARTS)


def slim(value: Any, *, depth: int = 0, keep: bool = False) -> Any:
    """Drop identity fields and long nested sample arrays. Top-level rows stay."""
    if depth > 10:
        return _DROP
    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            name = str(key)
            if _secret(name):
                continue
            child_keep = keep or name in {"hrvReadings", "readings"}
            child = slim(item, depth=depth + 1, keep=child_keep)
            if child is _DROP:
                continue
            cleaned[name] = child
        return cleaned
    if isinstance(value, list):
        if not keep and depth > 0 and len(value) > 48:
            return _DROP
        return [child for item in value if (child := slim(item, depth=depth + 1, keep=keep)) is not _DROP]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    if isinstance(value, (date,)):
        return value.isoformat()
    return _DROP


def http_status(exc: BaseException) -> int | None:
    """Status code from a Garmin exception, without keeping the response text."""
    status = getattr(exc, "status_code", None)
    if isinstance(status, int):
        return status
    response = getattr(exc, "response", None)
    status = getattr(response, "status_code", None)
    if isinstance(status, int):
        return status
    match = _STATUS_RE.search(str(exc))
    return int(match.group(1)) if match else None


def call_retry(fn: Callable[[], Any], attempts: int = 5) -> Any:
    """Retry rate limits and dropped connections. A 4xx other than 429 is final."""
    delay = 3.0
    last: BaseException | None = None
    for _ in range(attempts):
        try:
            return fn()
        except GarminConnectAuthenticationError:
            raise
        except GarminConnectTooManyRequestsError as exc:
            last = exc
        except GarminConnectConnectionError as exc:
            status = http_status(exc)
            if status is not None and 400 <= status < 500:
                raise
            last = exc
        if last is not None:
            time.sleep(delay)
            delay = min(delay * 2, 60)
    if last is not None:
        raise last
    raise RuntimeError("retry produced no result")


def hrv_summary_row(row: dict[str, Any]) -> dict[str, Any]:
    """One CSV/JSON row for a night. The account id is not on this object."""
    baseline = row.get("baseline") if isinstance(row.get("baseline"), dict) else {}
    return {
        "date": row.get("calendarDate"),
        "lastNightAvg": row.get("lastNightAvg"),
        "weeklyAvg": row.get("weeklyAvg"),
        "fiveMinHigh": row.get("lastNight5MinHigh"),
        "status": row.get("status"),
        "feedback": row.get("feedbackPhrase"),
        "baselineLow": baseline.get("balancedLow"),
        "baselineHigh": baseline.get("balancedUpper"),
        "lowUpper": baseline.get("lowUpper"),
        "marker": baseline.get("markerValue"),
    }


def write_json(path: Path, payload: Any) -> None:
    path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def write_flat_csv(path: Path, rows: list[dict[str, Any]]) -> None:
    keys: list[str] = []
    flat: list[dict[str, Any]] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        item: dict[str, Any] = {}
        for key, value in row.items():
            if isinstance(value, (dict, list)):
                continue
            if key not in keys:
                keys.append(key)
            item[key] = value
        if item:
            flat.append(item)
    if not keys:
        return
    with path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=keys, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(flat)


def _warn(warnings: list[str], name: str, exc: BaseException) -> None:
    warnings.append(f"{name}: {type(exc).__name__}")


def _rows_from(piece: Any) -> list[Any]:
    if piece is None:
        return []
    if isinstance(piece, list):
        return piece
    return [piece]


def pull_chunks(
    name: str,
    fn: Callable[[str, str], Any],
    start: date,
    end: date,
    window: int,
    warnings: list[str],
) -> list[Any]:
    """Walk a date range. A 400 shrinks the window once, down to 28 days."""
    rows: list[Any] = []
    cursor = start
    while cursor <= end:
        chunk_end = min(cursor + timedelta(days=window - 1), end)
        start_text = cursor.isoformat()
        end_text = chunk_end.isoformat()
        try:
            piece = call_retry(lambda start_text=start_text, end_text=end_text: fn(start_text, end_text))
        except (GarminConnectAuthenticationError, GarminConnectTooManyRequestsError):
            raise
        except Exception as exc:
            if window > 28 and http_status(exc) == 400:
                rows.extend(pull_chunks(name, fn, cursor, chunk_end, 28, warnings))
            else:
                _warn(warnings, name, exc)
            cursor = chunk_end + timedelta(days=1)
            continue
        rows.extend(_rows_from(piece))
        cursor = chunk_end + timedelta(days=1)
    return rows


def collect_hrv_summaries(client: Any, today: date, warnings: list[str]) -> list[dict[str, Any]]:
    """Daily HRV summaries, newest window first, until a window has no nights."""
    collected: dict[str, dict[str, Any]] = {}
    window_end = today
    for _ in range(6):
        window_start = window_end - timedelta(days=HRV_WINDOW_DAYS)
        try:
            payload = call_retry(
                lambda start=window_start.isoformat(), end=window_end.isoformat(): client.get_hrv_data_range(start, end)
            )
        except GarminConnectAuthenticationError:
            raise
        except Exception as exc:
            _warn(warnings, "HRV-historik", exc)
            break
        summaries = payload.get("hrvSummaries") if isinstance(payload, dict) else None
        useful = [
            row
            for row in summaries or []
            if isinstance(row, dict) and (row.get("lastNightAvg") is not None or row.get("weeklyAvg") is not None)
        ]
        if not useful:
            break
        for row in useful:
            shaped = hrv_summary_row(row)
            day = shaped.get("date")
            if isinstance(day, str) and day:
                collected[day] = shaped
        window_end = window_start - timedelta(days=1)
    return [collected[day] for day in sorted(collected)]


def _done_nights(path: Path) -> set[str]:
    done: set[str] = set()
    if not path.exists():
        return done
    for line in path.read_text(encoding="utf-8").splitlines():
        if not line.strip():
            continue
        try:
            item = json.loads(line)
        except json.JSONDecodeError:
            continue
        day = item.get("date") if isinstance(item, dict) else None
        if isinstance(day, str):
            done.add(day)
    return done


def export_nights(
    client: Any,
    dates: list[str],
    path: Path,
    warnings: list[str],
    log: Callable[[str], None],
) -> int:
    """Append overnight 5-minute HRV readings. Dates already in the file are skipped."""
    done = _done_nights(path)
    pending = [day for day in dates if day not in done]
    total = len(dates)
    finished = total - len(pending)
    if not pending:
        log(f"HRV-nætter {total}/{total}")
        return total
    with path.open("a", encoding="utf-8") as handle:
        for day in pending:
            try:
                payload = call_retry(lambda day=day: client.get_hrv_data(day))
            except (GarminConnectAuthenticationError, GarminConnectTooManyRequestsError):
                raise
            except GarminConnectConnectionError as exc:
                status = http_status(exc)
                if status is None or not 400 <= status < 500:
                    _warn(warnings, f"HRV-nat {day}", exc)
                    continue
                payload = {}
            except Exception as exc:
                _warn(warnings, f"HRV-nat {day}", exc)
                continue
            readings = []
            raw = payload.get("hrvReadings") if isinstance(payload, dict) else None
            for item in raw or []:
                if not isinstance(item, dict) or item.get("hrvValue") is None:
                    continue
                readings.append({"t": item.get("readingTimeLocal"), "v": item.get("hrvValue")})
            record = {"date": day, "count": len(readings), "readings": readings}
            handle.write(json.dumps(record, ensure_ascii=False) + "\n")
            handle.flush()
            finished += 1
            if finished == total or finished % 25 == 0:
                log(f"HRV-nætter {finished}/{total}")
            time.sleep(0.2)
    return finished


def readings_csv(jsonl_path: Path, csv_path: Path) -> int:
    """Flatten the night file to date, time, hrv. A later line for the same date wins."""
    nights: dict[str, list[Any]] = {}
    if jsonl_path.exists():
        for line in jsonl_path.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            try:
                item = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(item, dict) and isinstance(item.get("date"), str):
                nights[item["date"]] = item.get("readings") or []
    count = 0
    with csv_path.open("w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(["date", "time", "hrv"])
        for day in sorted(nights):
            for reading in nights[day]:
                if not isinstance(reading, dict):
                    continue
                writer.writerow([day, reading.get("t"), reading.get("v")])
                count += 1
    return count


def _save_series(dest: Path, stem: str, rows: list[Any]) -> int:
    cleaned = slim(rows)
    if not isinstance(cleaned, list):
        cleaned = []
    write_json(dest / f"{stem}.json", cleaned)
    dict_rows = [row for row in cleaned if isinstance(row, dict)]
    write_flat_csv(dest / f"{stem}.csv", dict_rows)
    return len(cleaned)


def export(
    client: Any,
    dest: Path,
    today: date | None = None,
    log: Callable[[str], None] | None = None,
) -> dict[str, Any]:
    """Write the Epix extract. HRV summaries land before the slower night loop."""
    speak = log or (lambda message: print(message, flush=True))
    today = today or date.today()
    dest.mkdir(parents=True, exist_ok=True)
    warnings: list[str] = []
    try:
        devices = call_retry(client.get_devices)
    except GarminConnectAuthenticationError:
        raise
    except Exception as exc:
        _warn(warnings, "Enheder", exc)
        devices = []
    watch = find_epix(devices)
    write_json(
        dest / "device.json",
        {
            "watch": watch,
            "source": "Garmin Connect-synk. Ikke en USB-udlæsning af uret.",
        },
    )
    speak(f"Ur: {watch['name'] if watch else 'Epix blev ikke fundet'}")

    summaries = collect_hrv_summaries(client, today, warnings)
    write_json(dest / "hrv_daily.json", summaries)
    write_flat_csv(dest / "hrv_daily.csv", summaries)
    first = summaries[0]["date"] if summaries else None
    last = summaries[-1]["date"] if summaries else None
    speak(f"HRV-resume: {len(summaries)} nætter, {first} til {last}")

    night_path = dest / "hrv_nights.jsonl"
    dates = [row["date"] for row in summaries if isinstance(row.get("date"), str)]
    counts: dict[str, int] = {"hrv_daily": len(summaries)}
    reading_count = 0
    try:
        export_nights(client, list(reversed(dates)), night_path, warnings, speak)
        reading_count = readings_csv(night_path, dest / "hrv_readings.csv")
        speak(f"HRV-målinger: {reading_count}")
        _export_series(client, dest, today, warnings, counts, speak)
    finally:
        reading_count = readings_csv(night_path, dest / "hrv_readings.csv")
        index = _index(dest, watch, summaries, first, last, reading_count, counts, warnings)
        write_json(dest / "index.json", index)
    return index


def _index(
    dest: Path,
    watch: dict[str, Any] | None,
    summaries: list[dict[str, Any]],
    first: str | None,
    last: str | None,
    reading_count: int,
    counts: dict[str, int],
    warnings: list[str],
) -> dict[str, Any]:
    return {
        "exportedAt": date.today().isoformat(),
        "dir": str(dest),
        "source": (
            "Garmin Connect-synk fra Epix Pro Gen 2. "
            "Ikke en USB-udlæsning og ikke sekund-for-sekund optisk puls. "
            "Aktiviteternes originale FIT-filer er ikke hentet."
        ),
        "watch": watch,
        "hrv": {
            "summaries": len(summaries),
            "first": first,
            "last": last,
            "readings": reading_count,
        },
        "counts": counts,
        "warnings": warnings,
        "omitted": [
            "serienummer",
            "GPS",
            "ejer",
            "konto-id",
            "FIT-originaler",
            "sekundpuls, SpO2-kurver og respirationskurver pr. døgn",
        ],
    }


def _export_series(
    client: Any,
    dest: Path,
    today: date,
    warnings: list[str],
    counts: dict[str, int],
    speak: Callable[[str], None],
) -> None:
    """Save the other Connect range series for the last three years."""
    span_start = today - timedelta(days=SPAN_DAYS)
    datasets: list[tuple[str, str, Callable[[str, str], Any], int]] = [
        ("Søvn", "sleep", client.get_sleep_daily, 84),
        ("Hvilepuls", "rhr", client.get_rhr_daily, 360),
        ("Skridt", "steps", client.get_daily_steps, 84),
        ("Kalorier", "calories", client.get_calories_daily, 360),
        ("Body Battery", "body_battery", client.get_body_battery, 28),
        ("VO2", "max_metrics", client.get_max_metrics_range, 360),
        ("Intensitet", "intensity_weeks", client.get_weekly_intensity_minutes, 360),
        ("Hill score", "hill_score", client.get_hill_score, 360),
        ("Blodtryk", "blood_pressure", client.get_blood_pressure, 360),
        ("Aktiviteter", "activities", client.get_activities_by_date, 120),
    ]
    for label, stem, fn, window in datasets:
        rows = pull_chunks(label, fn, span_start, today, window, warnings)
        counts[stem] = _save_series(dest, stem, rows)
        speak(f"{label}: {counts[stem]}")

    week_end = today
    stress_rows: list[Any] = []
    step_weeks: list[Any] = []
    for _ in range(3):
        end_text = week_end.isoformat()
        try:
            stress_rows.extend(_rows_from(call_retry(lambda end_text=end_text: client.get_weekly_stress(end_text, 52))))
        except (GarminConnectAuthenticationError, GarminConnectTooManyRequestsError):
            raise
        except Exception as exc:
            _warn(warnings, "Stress-uger", exc)
        try:
            step_weeks.extend(_rows_from(call_retry(lambda end_text=end_text: client.get_weekly_steps(end_text, 52))))
        except (GarminConnectAuthenticationError, GarminConnectTooManyRequestsError):
            raise
        except Exception as exc:
            _warn(warnings, "Skridt-uger", exc)
        week_end -= timedelta(weeks=52)
    counts["weekly_stress"] = _save_series(dest, "weekly_stress", stress_rows)
    counts["weekly_steps"] = _save_series(dest, "weekly_steps", step_weeks)
    speak(f"Stress-uger: {counts['weekly_stress']}")


def main() -> None:
    """Log in with the local token store and write export/epix-pro-gen2."""
    from garminconnect import Garmin

    tokenstore = os.getenv("GARMINTOKENS", "~/.garminconnect")
    dest = Path(__file__).resolve().parents[1] / "export" / "epix-pro-gen2"
    try:
        client = Garmin()
        client.login(tokenstore=tokenstore)
        index = export(client, dest)
    except Exception as exc:
        print(f"FAILED eksport: {type(exc).__name__}", flush=True)
        raise
    hrv = index["hrv"]
    print(
        f"DONE eksport: {index['dir']} resume={hrv['summaries']} fra={hrv['first']} til={hrv['last']} maalinger={hrv['readings']}",
        flush=True,
    )


if __name__ == "__main__":
    main()
