#!/usr/bin/env bash
# Hourly: rebuild encrypted Render snapshot and push render_site/ if changed.
set -uo pipefail
REPO=${REPO_DIR:?set REPO_DIR}
BRANCH=${GITHUB_DEFAULT_BRANCH:-main}
[ -n "${ENV_FILE:-}" ] && { set -a; . "$ENV_FILE"; set +a; }
export GARMINTOKENS=${GARMINTOKENS:-$HOME/.garminconnect}
[ -n "${GITHUB_PUSH_TOKEN:-}" ] || { echo "$(date) no GITHUB_PUSH_TOKEN; skip"; exit 1; }
# token is read from env by the helper; never stored in config/URL
GH=(git -c credential.helper= -c 'credential.helper=!f(){ echo username=x-access-token; echo "password=$GITHUB_PUSH_TOKEN"; }; f')
if [ ! -d "$REPO/.git" ]; then
  "${GH[@]}" clone -b "$BRANCH" "https://github.com/${GITHUB_REPOSITORY:?}.git" "$REPO" || exit 1
fi
cd "$REPO"
git config user.name "Grok Bot"; git config user.email "grokbot@users.noreply.github.com"
"${GH[@]}" pull --rebase origin "$BRANCH" || { git rebase --abort 2>/dev/null; exit 1; }
python scripts/publish_render.py || exit 1
# Mirror the encrypted analysis store (render-data branch) into the snapshot so analyses survive API/GitHub outages.
if "${GH[@]}" fetch -q origin render-data 2>/dev/null && git show FETCH_HEAD:render-data/analyses.enc.json > /tmp/analyses.src.json 2>/dev/null; then
  python scripts/mirror_analyses.py /tmp/analyses.src.json || echo "$(date) analyses mirror failed"
else
  echo "$(date) analyses mirror skipped (no data branch)"
fi
rm -f /tmp/analyses.src.json
if git show FETCH_HEAD:render-data/body.enc.json > /tmp/body.src.json 2>/dev/null; then
  python scripts/mirror_analyses.py /tmp/body.src.json body.enc.json dp-dashboard:body:v1 || echo "$(date) body mirror failed"
fi
rm -f /tmp/body.src.json
# Early warning: probe Google OAuth on Render (status codes + non-secret fingerprints only).
ALERT=${COACH_STATE_DIR:-./coach-state}/alerts/google_calendar.txt; mkdir -p "$(dirname "$ALERT")"
GS=$(curl -s -m 60 -w ' HTTP=%{http_code}' "${RENDER_URL:?set RENDER_URL}/api/health/google" 2>/dev/null)
case "$GS" in
  *HTTP=200) rm -f "$ALERT" ;;
  *HTTP=503*) [ -f "$ALERT" ] || echo "$(date -Iseconds) Google Calendar OAuth failing: $GS" > "$ALERT"; echo "$(date) ALERT google oauth: $GS" ;;
  *) echo "$(date) google health probe inconclusive: $GS" ;;
esac
git add -A render_site
if git diff --cached --quiet; then echo "$(date) no change"; exit 0; fi
git commit -qm "Hourly encrypted snapshot" || exit 1
for i in 1 2 3; do
  if "${GH[@]}" push origin "$BRANCH"; then echo "$(date) pushed"; exit 0; fi
  # Copilot pushed meanwhile: rebase our snapshot commit on top and retry
  "${GH[@]}" pull --rebase origin "$BRANCH" || { git rebase --abort 2>/dev/null; exit 1; }
done
echo "$(date) push failed"; exit 1
