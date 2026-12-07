#!/usr/bin/env bash
# Export an encrypted snapshot and deploy it to Netlify.
#
# Needs (env): GARMINTOKENS, DASHBOARD_PASSWORD, NETLIFY_AUTH_TOKEN, NETLIFY_SITE_ID
# Optional:    OUT_DIR (default /tmp/dp-site), PYTHON (default: project .venv), NO_DEPLOY=1 (export only)
#
# Garmin tokens are only read by the export process. They are never copied into OUT_DIR, and the
# deploy is aborted if anything unexpected (or token-like) is found there.
set -euo pipefail

PROJECT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
OUT_DIR="${OUT_DIR:-/tmp/dp-site}"
PYTHON="${PYTHON:-$PROJECT_DIR/.venv/bin/python}"

for name in GARMINTOKENS DASHBOARD_PASSWORD; do
  if [ -z "${!name:-}" ]; then echo "publish: $name is not set" >&2; exit 1; fi
done
if [ "${NO_DEPLOY:-0}" != "1" ]; then
  for name in NETLIFY_AUTH_TOKEN NETLIFY_SITE_ID; do
    if [ -z "${!name:-}" ]; then echo "publish: $name is not set" >&2; exit 1; fi
  done
fi

case "$(realpath -m "$OUT_DIR")" in
  "$(realpath -m "$GARMINTOKENS")"*|"$PROJECT_DIR"*) echo "publish: OUT_DIR must be outside the project and token folders" >&2; exit 1 ;;
esac

cd "$PROJECT_DIR"
"$PYTHON" -m garmin_mcp.export_static --out "$OUT_DIR"

# Safety net: only known files may be published, and nothing token-like.
# ./.netlify/ is netlify-cli's local state (the CLI never uploads dot-folders); it is still token-scanned below.
unexpected="$(cd "$OUT_DIR" && find . -type f ! -path './.netlify/*' \
  ! -path './index.html' ! -path './app.js' ! -path './sw.js' ! -path './manifest.webmanifest' \
  ! -path './data.enc.json' ! -path './photos.enc.json' ! -path './netlify.toml' ! -path './_headers' \
  ! -path './robots.txt' ! -path './static/*.woff2' ! -path './static/unlock-bg.webp' ! -path './static/icons/*.png' -print)"
if [ -n "$unexpected" ]; then
  echo "publish: unexpected files in $OUT_DIR, refusing to deploy:" >&2
  echo "$unexpected" >&2
  exit 1
fi
if grep -rIl -E 'oauth_token|oauth_token_secret|access_token|refresh_token|di_token|GARMINTOKENS' "$OUT_DIR" \
     --exclude=data.enc.json --exclude=photos.enc.json >/dev/null 2>&1; then
  echo "publish: token-like text found in $OUT_DIR, refusing to deploy" >&2
  exit 1
fi

if [ "${NO_DEPLOY:-0}" = "1" ]; then
  echo "publish: export done in $OUT_DIR (NO_DEPLOY=1, not deployed)"
  exit 0
fi

# Run from OUT_DIR so its netlify.toml is used; _headers in the folder applies as well.
cd "$OUT_DIR"
NETLIFY_AUTH_TOKEN="$NETLIFY_AUTH_TOKEN" npx -y netlify-cli deploy --prod --dir "$OUT_DIR" --site "$NETLIFY_SITE_ID" --message "snapshot $(date -Iseconds)"
