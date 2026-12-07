"""Copy the encrypted analysis store into render_site/ as a fallback mirror.

Usage: python scripts/mirror_analyses.py SRC.json [TARGET_NAME AAD]
(SRC = render-data/analyses.enc.json or body.enc.json from the data branch)
Re-encrypts with the snapshot's salt if it differs, so the app's key opens it. Needs DASHBOARD_PASSWORD.
Never prints secrets or plaintext.
"""
import json
import os
import sys
from pathlib import Path

PROJECT_DIR = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_DIR))
from garmin_mcp import export_static  # noqa: E402

AAD = b"dp-dashboard:analyses:v1"


def main() -> int:
    src = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    name = sys.argv[2] if len(sys.argv) > 2 else "analyses.enc.json"
    aad = sys.argv[3].encode() if len(sys.argv) > 3 else AAD
    site = PROJECT_DIR / "render_site"
    data_doc = json.loads((site / "data.enc.json").read_text(encoding="utf-8"))
    if not src.get("ciphertext"):
        print("mirror_analyses: source is not an encrypted doc", file=sys.stderr)
        return 1
    if src.get("salt") != data_doc.get("salt"):
        payload = export_static.decrypt_json(src, os.environ["DASHBOARD_PASSWORD"])
        src = export_static.encrypt_json(payload, os.environ["DASHBOARD_PASSWORD"],
                                         salt=export_static.unb64(data_doc["salt"]),
                                         iterations=int(data_doc["iterations"]), aad=aad,
                                         generatedAt=src.get("generatedAt"))
    target = site / name
    new = json.dumps(src)
    if not target.exists() or target.read_text(encoding="utf-8") != new:
        target.write_text(new, encoding="utf-8")
    print(f"mirror_analyses: wrote {target.relative_to(PROJECT_DIR)} ({len(new)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
