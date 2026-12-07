"""Build a locally authenticated encrypted dashboard snapshot for Render."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
OUT_DIR = PROJECT_DIR / "render_site"
ALLOWED = {
    ".gitkeep",
    "index.html",
    "app.js",
    "sw.js",
    "manifest.webmanifest",
    "data.enc.json",
    "photos.enc.json",
    "analyses.enc.json",
    "body.enc.json",
    "netlify.toml",
    "_headers",
    "robots.txt",
    "privacy.html",
    "static/unlock-bg.webp",
    "static/icons/apple-touch-icon.png",
    "static/icons/icon-192.png",
    "static/icons/icon-512.png",
    "static/outfit-variable.woff2",
    "static/barlow-condensed-500.woff2",
    "static/barlow-condensed-600.woff2",
    "static/barlow-condensed-700.woff2",
}
TOKEN_MARKERS = (b"oauth_token", b"oauth_token_secret", b"access_token",
                 b"refresh_token", b"di_token", b"GARMINTOKENS")


def main() -> None:
    for name in ("GARMINTOKENS", "DASHBOARD_PASSWORD"):
        if not os.getenv(name):
            raise SystemExit(f"publish_render: {name} is not set")
    token_path = Path(os.environ["GARMINTOKENS"]).expanduser().resolve()
    if token_path == OUT_DIR.resolve() or OUT_DIR.resolve() in token_path.parents or token_path in OUT_DIR.resolve().parents:
        raise SystemExit("publish_render: token storage and render_site must be separate")

    subprocess.run(
        [sys.executable, "-m", "garmin_mcp.export_static", "--out", str(OUT_DIR)],
        cwd=PROJECT_DIR,
        check=True,
    )
    unexpected = []
    for path in OUT_DIR.rglob("*"):
        if not path.is_file():
            continue
        relative = path.relative_to(OUT_DIR).as_posix()
        if relative.startswith("static/") and relative.endswith(".woff2"):
            continue
        if relative not in ALLOWED:
            unexpected.append(relative)
    if unexpected:
        raise SystemExit("publish_render: unexpected files in render_site: " + ", ".join(unexpected))

    for path in OUT_DIR.rglob("*"):
        if not path.is_file() or path.name in {"data.enc.json", "photos.enc.json", "analyses.enc.json", "body.enc.json"}:
            continue
        content = path.read_bytes()
        if any(marker in content for marker in TOKEN_MARKERS):
            raise SystemExit(f"publish_render: token-like text found in {path.relative_to(OUT_DIR)}")

    print(f"Encrypted snapshot exported to {OUT_DIR}.")
    print("Review the output, then commit and push render_site/ to the branch used by Render.")


if __name__ == "__main__":
    main()
