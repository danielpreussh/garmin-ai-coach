"""Export the dashboard as an encrypted static site (Netlify / iPhone home-screen app).

    GARMINTOKENS=~/.garminconnect DASHBOARD_PASSWORD=... python -m garmin_mcp.export_static --out /tmp/dp-site

Everything personal (Garmin data, photos) is encrypted with AES-256-GCM using a key derived
from DASHBOARD_PASSWORD (PBKDF2-SHA256). Only generatedAt and the KDF parameters are in clear.
Garmin tokens are only read by the login inside this process and are never written to --out.
"""

from __future__ import annotations

import argparse
import base64
import gzip
import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC

PACKAGE_DIR = Path(__file__).resolve().parent
STATIC_DIR = PACKAGE_DIR / "static"
PAGE = PACKAGE_DIR / "dashboard.html"

ITERATIONS = 600_000  # OWASP 2023 recommendation for PBKDF2-HMAC-SHA256 (>= 310k required).
MIN_ITERATIONS = 310_000
DATA_AAD = b"dp-dashboard:data:v1"
PHOTOS_AAD = b"dp-dashboard:photos:v1"
ACTIVITY_LIMIT = 30
PHOTOS = ("gefion.webp", "finish.webp", "run.webp", "bike1.webp", "bike2.webp", "avatar.webp")
# Non-personal assets copied in clear: fonts, icons and the heavily blurred unlock background.
PUBLIC_ASSETS = (
    "outfit-variable.woff2",
    "barlow-condensed-500.woff2",
    "barlow-condensed-600.woff2",
    "barlow-condensed-700.woff2",
    "unlock-bg.webp",
    "icons/apple-touch-icon.png",
    "icons/icon-192.png",
    "icons/icon-512.png",
)
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self'; connect-src 'self'; manifest-src 'self'; worker-src 'self'; object-src 'none'; "
    "base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
)
THEME = "#0c0e12"


PRIVACY_HTML = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Privacy policy – Garmin AI Coach</title>
<meta name="theme-color" content="#0c0e12">
<style>
  @font-face { font-family: "Outfit"; src: url("/static/outfit-variable.woff2") format("woff2"); font-weight: 100 900; font-display: swap; }
  :root { color-scheme: dark; }
  body { margin: 0; background: #0c0e12; color: #f6f2ea; font: 16px/1.6 "Outfit", system-ui, -apple-system, sans-serif; }
  main { max-width: 720px; margin: 0 auto; padding: 40px 20px 64px; }
  .card { background: #151920; border: 1px solid rgba(255,255,255,0.08); border-radius: 18px; padding: 24px; margin-top: 20px; }
  h1 { font-size: 30px; margin: 0 0 4px; }
  h2 { font-size: 19px; margin: 0 0 8px; color: #ff6b2c; }
  p, li { color: #d9d4cb; }
  .muted { color: #9aa3ae; font-size: 14px; }
  a { color: #49c2ff; }
</style>
</head>
<body>
<main>
  <h1>Privacy policy</h1>
  <p class="muted">Garmin AI Coach · last updated 19 October 2026</p>
  <section class="card">
    <h2>English</h2>
    <p>Garmin AI Coach is a personal app used only by ejeren. It is not offered to anyone else.</p>
    <ul>
      <li>The app reads the owner's own Google Calendar training events to show and adjust his training plan. With his permission it may update those training events (for example, moving a session).</li>
      <li>It also shows his own Garmin training data. All personal data is encrypted, and the app is protected by a password.</li>
      <li>No data is shared with or sold to anyone, and it is not used for advertising.</li>
      <li>Access to Google can be revoked at any time at <a href="https://myaccount.google.com/permissions">myaccount.google.com/permissions</a>.</li>
    </ul>
    <p>Contact: <a href="mailto:din-email@example.com">din-email@example.com</a></p>
  </section>
  <section class="card" lang="da">
    <h2>Dansk</h2>
    <p>Garmin AI Coach er en personlig app, som kun bruges af ejeren. Appen læser hans egne træningsbegivenheder i Google Kalender for at vise og tilpasse hans træningsplan. Data deles ikke og sælges ikke. Kontakt: <a href="mailto:din-email@example.com">din-email@example.com</a>.</p>
  </section>
  <p class="muted"><a href="/">Garmin AI Coach</a></p>
</main>
</body>
</html>
"""


# --- Crypto (format shared with the WebCrypto code in dashboard.html) -------

def b64(data: bytes) -> str:
    return base64.b64encode(data).decode("ascii")


def unb64(text: str) -> bytes:
    return base64.b64decode(text.encode("ascii"), validate=True)


def derive_key(password: str, salt: bytes, iterations: int = ITERATIONS) -> bytes:
    """32-byte AES key: PBKDF2-HMAC-SHA256(password, salt, iterations)."""
    if iterations < MIN_ITERATIONS:
        raise ValueError(f"iterations must be >= {MIN_ITERATIONS}")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=iterations)
    return kdf.derive(password.encode("utf-8"))


def encrypt_bytes(plain: bytes, key: bytes, salt: bytes, iterations: int, aad: bytes, **clear: Any) -> dict[str, Any]:
    """gzip + AES-256-GCM. ciphertext = encrypted bytes || 16-byte tag (what WebCrypto expects)."""
    iv = secrets.token_bytes(12)
    ciphertext = AESGCM(key).encrypt(iv, gzip.compress(plain, mtime=0), aad)
    return {
        "v": 1,
        "alg": "AES-256-GCM",
        "kdf": "PBKDF2-SHA256",
        "iterations": iterations,
        "salt": b64(salt),
        "iv": b64(iv),
        "compression": "gzip",
        "aad": aad.decode("ascii"),
        **clear,
        "ciphertext": b64(ciphertext),
    }


def decrypt_bytes(doc: dict[str, Any], key: bytes) -> bytes:
    plain = AESGCM(key).decrypt(unb64(doc["iv"]), unb64(doc["ciphertext"]), doc["aad"].encode("ascii"))
    return gzip.decompress(plain) if doc.get("compression") == "gzip" else plain


def encrypt_json(obj: Any, password: str, salt: bytes | None = None, iterations: int = ITERATIONS,
                 aad: bytes = DATA_AAD, **clear: Any) -> dict[str, Any]:
    salt = salt or secrets.token_bytes(16)
    key = derive_key(password, salt, iterations)
    plain = json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    return encrypt_bytes(plain, key, salt, iterations, aad, **clear)


def decrypt_json(doc: dict[str, Any], password: str) -> Any:
    key = derive_key(password, unb64(doc["salt"]), int(doc["iterations"]))
    return json.loads(decrypt_bytes(doc, key).decode("utf-8"))


# --- Data -------------------------------------------------------------------

def build_bundle(activity_limit: int = ACTIVITY_LIMIT) -> dict[str, Any]:
    """Same payloads the local server returns, plus km splits for the latest activities."""
    from garmin_mcp import dashboard  # Imported here so crypto helpers work without Garmin deps.

    data = dashboard.dashboard_payload(refresh=True)
    warnings: list[str] = []
    records = races = vo2 = None
    try:
        records = dashboard.records_payload(refresh=True)
    except Exception as exc:
        warnings.append(f"Rekorder: {type(exc).__name__}")
    try:
        races = dashboard.races_payload(refresh=True)
    except Exception as exc:
        warnings.append(f"Løb: {type(exc).__name__}")
    try:
        vo2 = dashboard.vo2max_payload(refresh=True)
    except Exception as exc:
        warnings.append(f"VO2max: {type(exc).__name__}")
    activities: dict[str, Any] = {}
    for activity in (data.get("activities") or [])[:activity_limit]:
        if not activity.get("distance") or activity.get("sport") == "gym":
            continue
        try:
            activities[str(activity["id"])] = dashboard.activity_extra(int(activity["id"]))
        except Exception as exc:
            warnings.append(f"Splits {activity.get('date')}: {type(exc).__name__}")
    return {
        "version": 1,
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dashboard": data,
        "records": records,
        "races": races,
        "vo2max": vo2,
        "activities": activities,
        "exportWarnings": warnings,
    }


# --- Site -------------------------------------------------------------------

def _existing_salt(out: Path, iterations: int) -> bytes | None:
    """Keep the salt between exports so 'Husk på denne enhed' survives data updates."""
    try:
        doc = json.loads((out / "data.enc.json").read_text(encoding="utf-8"))
        if int(doc.get("iterations", 0)) == iterations:
            salt = unb64(doc["salt"])
            return salt if len(salt) >= 16 else None
    except (OSError, ValueError, KeyError, TypeError):
        return None
    return None


def static_page(html: str, build: str) -> tuple[str, str]:
    """dashboard.html -> (index.html, app.js): static mode, external script for the CSP, PWA tags."""
    match = re.search(r"<script>(.*)</script>", html, re.S)
    if not match:
        raise RuntimeError("dashboard.html has no inline script")
    script = match.group(1)
    page = html[: match.start()] + f'<script src="/app.js?v={build}"></script>' + html[match.end():]
    page = page.replace('<html lang="da">', '<html lang="da" data-mode="static">', 1)
    head = (
        '  <meta name="robots" content="noindex, nofollow">\n'
        f'  <meta name="theme-color" content="{THEME}">\n'
        '  <meta name="apple-mobile-web-app-capable" content="yes">\n'
        '  <meta name="mobile-web-app-capable" content="yes">\n'
        '  <meta name="apple-mobile-web-app-status-bar-style" content="black-translucent">\n'
        '  <meta name="apple-mobile-web-app-title" content="AI Coach">\n'
        '  <link rel="manifest" href="/manifest.webmanifest">\n'
        '  <link rel="apple-touch-icon" href="/static/icons/apple-touch-icon.png">\n'
        '  <link rel="icon" type="image/png" sizes="192x192" href="/static/icons/icon-192.png">\n'
    )
    page = page.replace("  <style>", head + "  <style>", 1)
    return page, script


def manifest() -> dict[str, Any]:
    return {
        "name": "Garmin AI Coach",
        "short_name": "AI Coach",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": THEME,
        "theme_color": THEME,
        "lang": "da",
        "icons": [
            {"src": "/static/icons/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any maskable"},
            {"src": "/static/icons/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any maskable"},
            {"src": "/static/icons/apple-touch-icon.png", "sizes": "180x180", "type": "image/png"},
        ],
    }


def service_worker(version: str, shell: list[str]) -> str:
    return f"""// Garmin AI Coach service worker: app shell cached, encrypted data network-first.
const VERSION = "dp-{version}";
const SHELL = {json.dumps(shell)};
const NETWORK_FIRST = ["/data.enc.json", "/photos.enc.json", "/analyses.enc.json", "/body.enc.json", "/api/calendar", "/api/analyses", "/api/body"];
self.addEventListener("install", (event) => {{
  event.waitUntil(caches.open(VERSION).then((cache) => cache.addAll(SHELL)).then(() => self.skipWaiting()));
}});
self.addEventListener("activate", (event) => {{
  event.waitUntil(caches.keys()
    .then((keys) => Promise.all(keys.filter((key) => key !== VERSION).map((key) => caches.delete(key))))
    .then(() => self.clients.claim()));
}});
self.addEventListener("fetch", (event) => {{
  const request = event.request;
  const url = new URL(request.url);
  if (request.method !== "GET" || url.origin !== location.origin) return;
  if (NETWORK_FIRST.includes(url.pathname)) {{
    event.respondWith(fetch(request).then((response) => {{
      if (response.ok) {{ const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(url.pathname, copy)); }}
      return response;
    }}).catch(() => caches.match(url.pathname).then((hit) => hit || Response.error())));
    return;
  }}
  // App shell (HTML/JS/CSS/manifest): network-first so a new deploy shows at once; cache only offline.
  const isStatic = url.pathname.startsWith("/static/");
  if (request.mode === "navigate" || !isStatic) {{
    const key = request.mode === "navigate" ? "/" : request;
    event.respondWith(fetch(request, {{ cache: "no-store" }}).then((response) => {{
      if (response.ok) {{ const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(key, copy)); }}
      return response;
    }}).catch(() => caches.match(key, {{ ignoreSearch: request.mode === "navigate" }}).then((hit) => hit || caches.match("/index.html") || Response.error())));
    return;
  }}
  // Fonts, icons, images: versioned by deploy (cache name), cache-first.
  event.respondWith(caches.match(request).then((hit) => hit || fetch(request).then((response) => {{
    if (response.ok) {{ const copy = response.clone(); caches.open(VERSION).then((cache) => cache.put(request, copy)); }}
    return response;
  }})));
}});
"""


def headers_rules() -> list[tuple[str, dict[str, str]]]:
    common = {
        "Content-Security-Policy": CSP,
        "X-Robots-Tag": "noindex, nofollow, noarchive",
        "X-Content-Type-Options": "nosniff",
        "X-Frame-Options": "DENY",
        "Referrer-Policy": "no-referrer",
        "Permissions-Policy": "camera=(), microphone=(), geolocation=(), interest-cohort=()",
        "Strict-Transport-Security": "max-age=31536000",
        "Cross-Origin-Opener-Policy": "same-origin",
    }
    return [
        ("/*", common),
        ("/data.enc.json", {"Cache-Control": "no-store"}),
        ("/photos.enc.json", {"Cache-Control": "public, max-age=0, must-revalidate"}),
        ("/sw.js", {"Cache-Control": "no-cache"}),
        ("/app.js", {"Cache-Control": "no-cache"}),
        ("/index.html", {"Cache-Control": "no-cache"}),
        ("/", {"Cache-Control": "no-cache"}),
    ]


def netlify_toml() -> str:
    lines = ["# Generated by export_static. Static site, no build step.", "[build]", '  publish = "."', ""]
    for path, values in headers_rules():
        lines += ["[[headers]]", f'  for = "{path}"', "  [headers.values]"]
        lines += [f'    {name} = "{value}"' for name, value in values.items()]
        lines.append("")
    return "\n".join(lines)


def headers_file() -> str:
    """Netlify _headers (always honoured for the published folder, also with CLI deploys)."""
    out = []
    for path, values in headers_rules():
        out.append(path)
        out += [f"  {name}: {value}" for name, value in values.items()]
    return "\n".join(out) + "\n"


def _write_photos(out: Path, key: bytes, salt: bytes, iterations: int) -> bool:
    """photos.enc.json; left untouched when photos and key are unchanged (keeps ETag/caches warm)."""
    blobs = {name: (STATIC_DIR / name).read_bytes() for name in PHOTOS if (STATIC_DIR / name).exists()}
    mac = hmac.new(key, PHOTOS_AAD, hashlib.sha256)
    for name, data in sorted(blobs.items()):
        mac.update(name.encode() + b"\0" + hashlib.sha256(data).digest())
    digest = mac.hexdigest()
    target = out / "photos.enc.json"
    try:
        if json.loads(target.read_text(encoding="utf-8")).get("digest") == digest:
            return False
    except (OSError, ValueError):
        pass
    plain = json.dumps({name: b64(data) for name, data in blobs.items()}).encode("ascii")
    target.write_text(json.dumps(encrypt_bytes(plain, key, salt, iterations, PHOTOS_AAD, digest=digest)), encoding="utf-8")
    return True


def write_site(out: Path, bundle: dict[str, Any], password: str, iterations: int = ITERATIONS,
               new_salt: bool = False) -> dict[str, Any]:
    """Write the complete static site into out. Returns a small summary."""
    out.mkdir(parents=True, exist_ok=True)
    salt = (None if new_salt else _existing_salt(out, iterations)) or secrets.token_bytes(16)
    key = derive_key(password, salt, iterations)
    plain = json.dumps(bundle, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    doc = encrypt_bytes(plain, key, salt, iterations, DATA_AAD, generatedAt=bundle.get("generatedAt"))
    (out / "data.enc.json").write_text(json.dumps(doc), encoding="utf-8")
    photos_changed = _write_photos(out, key, salt, iterations)

    static_out = out / "static"
    if static_out.exists():
        shutil.rmtree(static_out)  # Never leave old (possibly plaintext) assets behind.
    for name in PUBLIC_ASSETS:
        target = static_out / name
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(STATIC_DIR / name, target)

    html = PAGE.read_text(encoding="utf-8")
    shell_hash = hashlib.sha256(html.encode("utf-8") + b"".join((STATIC_DIR / n).read_bytes() for n in PUBLIC_ASSETS)).hexdigest()[:12]
    page, script = static_page(html, shell_hash)
    (out / "index.html").write_text(page, encoding="utf-8")
    (out / "app.js").write_text(script, encoding="utf-8")
    (out / "manifest.webmanifest").write_text(json.dumps(manifest(), indent=2), encoding="utf-8")
    shell = ["/", "/index.html", f"/app.js?v={shell_hash}", "/manifest.webmanifest"] + [f"/static/{n}" for n in PUBLIC_ASSETS]
    (out / "sw.js").write_text(service_worker(shell_hash, shell), encoding="utf-8")
    (out / "netlify.toml").write_text(netlify_toml(), encoding="utf-8")
    (out / "_headers").write_text(headers_file(), encoding="utf-8")
    (out / "robots.txt").write_text("User-agent: *\nDisallow: /\n", encoding="utf-8")
    (out / "privacy.html").write_text(PRIVACY_HTML, encoding="utf-8")
    return {
        "out": str(out),
        "plainBytes": len(plain),
        "dataBytes": (out / "data.enc.json").stat().st_size,
        "photosBytes": (out / "photos.enc.json").stat().st_size,
        "photosChanged": photos_changed,
        "activities": len(bundle.get("activities") or {}),
        "generatedAt": bundle.get("generatedAt"),
        "iterations": iterations,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Export the dashboard as an encrypted static site.")
    parser.add_argument("--out", required=True, type=Path, help="output folder, e.g. /tmp/dp-site")
    parser.add_argument("--activities", type=int, default=ACTIVITY_LIMIT, help="activities with km splits in the bundle")
    parser.add_argument("--iterations", type=int, default=ITERATIONS)
    parser.add_argument("--new-salt", action="store_true", help="new random salt (devices must log in again)")
    args = parser.parse_args()
    password = os.getenv("DASHBOARD_PASSWORD") or ""
    if not password:
        sys.exit("DASHBOARD_PASSWORD is not set")
    if len(password) < 12:
        print("warning: DASHBOARD_PASSWORD is shorter than 12 characters", file=sys.stderr)
    if args.iterations < MIN_ITERATIONS:
        sys.exit(f"--iterations must be >= {MIN_ITERATIONS}")
    out = args.out.expanduser().resolve()
    if out == PACKAGE_DIR or PACKAGE_DIR in out.parents:
        sys.exit("--out must be outside the package folder")
    bundle = build_bundle(args.activities)
    summary = write_site(out, bundle, password, args.iterations, args.new_salt)
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    main()
