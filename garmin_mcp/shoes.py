"""Running shoes: which shoe to use for each plan session, planned km per shoe, optional Garmin gear km."""

from __future__ import annotations

import json
import os
import re
from datetime import date
from pathlib import Path
from typing import Any

DEFAULT_PATH = Path(__file__).resolve().parents[1] / "shoes.json"
FIELDS = ("id", "name", "brand", "role", "use_for", "purchase_date", "price", "currency", "notes", "default")
SHOE_WARN_KM = 600


def shoes_path() -> Path:
    return Path(os.getenv("SHOES_PATH") or DEFAULT_PATH).expanduser()


def normalize_shoes(raw: Any) -> list[dict[str, Any]]:
    """Valid shoes only (need id and name); use_for is a list of strings."""
    if isinstance(raw, dict):
        raw = raw.get("shoes")
    out, seen = [], set()
    for item in raw if isinstance(raw, list) else []:
        if not isinstance(item, dict) or not item.get("id") or not item.get("name"):
            continue
        sid = str(item["id"])
        if sid in seen:
            continue
        seen.add(sid)
        shoe = {key: item[key] for key in FIELDS if item.get(key) not in (None, "")}
        shoe["id"] = sid
        uses = item.get("use_for") or []
        shoe["use_for"] = [str(u) for u in (uses if isinstance(uses, list) else [uses]) if str(u).strip()]
        shoe["default"] = bool(item.get("default"))
        out.append(shoe)
    return out


def load_shoes() -> list[dict[str, Any]]:
    try:
        return normalize_shoes(json.loads(shoes_path().read_text(encoding="utf-8")))
    except (OSError, json.JSONDecodeError):
        return []


def shoe_for(session: dict[str, Any], shoes: list[dict[str, Any]]) -> str | None:
    """Shoe id for a session: explicit session['shoe'], else first shoe whose use_for has the session type,
    else the default shoe. Matching is case-insensitive."""
    ids = {shoe["id"] for shoe in shoes}
    explicit = session.get("shoe")
    if explicit in ids:
        return explicit
    kind = str(session.get("type") or "").strip().lower()
    if kind:
        for shoe in shoes:
            if kind in {u.lower() for u in shoe["use_for"]}:
                return shoe["id"]
    default = next((shoe for shoe in shoes if shoe.get("default")), None)
    return default["id"] if default else None


def attach(plan: dict[str, Any], shoes: list[dict[str, Any]]) -> dict[str, Any]:
    """Add 'shoe' (id) to every session in the plan view (full list and the two-week list)."""
    if not isinstance(plan, dict) or not shoes:
        return plan
    for row in plan.get("sessions") or []:
        row["shoe"] = shoe_for(row, shoes)
    for week in plan.get("weeks") or []:
        for row in week.get("sessions") or []:
            if row.get("type") != "Ekstra":
                row["shoe"] = shoe_for(row, shoes)
    return plan


def _words(text: str) -> set[str]:
    return set(re.findall(r"[a-z0-9]+", text.lower()))


def match_gear(shoe: dict[str, Any], gear: list[dict[str, Any]]) -> dict[str, Any] | None:
    """Garmin gear item whose name/model contains every word of the shoe model (brand words optional)."""
    model = _words(shoe["name"]) - _words(shoe.get("brand", ""))
    model -= {"3", "0"} if "x1" in model else set()
    for item in gear:
        text = " ".join(str(item.get(k) or "") for k in ("displayName", "customMakeModel", "gearMakeName", "gearModelName"))
        if model and model <= _words(text):
            return item
    return None


def view(shoes: list[dict[str, Any]], sessions: list[dict[str, Any]], today: date,
         gear: dict[str, Any] | None = None) -> dict[str, Any]:
    """Per shoe: planned km/sessions in the plan (total and from today), session types, and Garmin km if found."""
    gear = gear or {"status": "unavailable", "items": []}
    items = gear.get("items") or []
    iso = today.isoformat()
    rows = []
    for shoe in shoes:
        mine = [s for s in sessions if shoe_for(s, shoes) == shoe["id"]]
        km = sum(float(s.get("est_distance_km") or 0) for s in mine)
        left = [s for s in mine if s["date"] >= iso]
        types: dict[str, int] = {}
        for s in mine:
            types[str(s.get("type"))] = types.get(str(s.get("type")), 0) + 1
        running = [x for x in left if float(x.get("est_distance_km") or 0) > 0]
        nxt = (running or left or [None])[0]
        matched = match_gear(shoe, items)
        rows.append({
            **shoe,
            "plannedKm": round(km, 1),
            "plannedSessions": sum(1 for s in mine if float(s.get("est_distance_km") or 0) > 0),
            "remainingKm": round(sum(float(s.get("est_distance_km") or 0) for s in left), 1),
            "types": [{"type": k, "count": v} for k, v in types.items()],
            "next": {"date": nxt["date"], "title": nxt.get("title")} if nxt else None,
            "garminKm": round(matched["totalKm"], 1) if matched and matched.get("totalKm") is not None else None,
            "garminActivities": matched.get("activities") if matched else None,
            "wearWarning": bool(matched and matched.get("totalKm") is not None
                                and matched["totalKm"] >= SHOE_WARN_KM),
            "kmToWarning": round(max(0, SHOE_WARN_KM - matched["totalKm"]), 1)
            if matched and matched.get("totalKm") is not None else None,
        })
    total = sum(r["plannedKm"] for r in rows)
    for r in rows:
        r["share"] = round(100 * r["plannedKm"] / total) if total else 0
    return {"shoes": rows, "gearStatus": gear.get("status"), "gearCount": len(items),
            "planFirst": min((s["date"] for s in sessions), default=None),
            "planLast": max((s["date"] for s in sessions), default=None)}


def fetch_gear(client: Any) -> dict[str, Any]:
    """Read-only Garmin gear lookup: running shoes with total km. Never creates or edits gear."""
    try:
        raw = client.get_gear(str(client.profile_id)) or []
    except Exception as exc:  # Optional data.
        return {"status": f"error:{type(exc).__name__}", "items": []}
    items = []
    for item in raw if isinstance(raw, list) else []:
        if str(item.get("gearTypeName") or "").lower() not in {"shoes", "sko", ""}:
            continue
        row = {k: item.get(k) for k in ("displayName", "customMakeModel", "gearMakeName", "gearModelName", "gearStatusName")}
        try:
            stats = client.get_gear_stats(item["uuid"]) or {}
            row["totalKm"] = (stats.get("totalDistance") or 0) / 1000
            row["activities"] = stats.get("totalActivities")
        except Exception:
            row["totalKm"] = None
        items.append(row)
    return {"status": "ok" if items else "empty", "items": items}
