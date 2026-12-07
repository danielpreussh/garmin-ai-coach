#!/usr/bin/env python3
"""POST a Grok analysis to Render. Usage: post_analysis.py FILE.json  (or '-' for stdin)
Optional prediction5k: {"seconds", "low", "high", "rationale" (kort dansk), "date"} -> Grok 5 km line.
A file with only {"predictions5k": [...]} replaces the backfilled Grok series."""
import json, os, sys, urllib.request, urllib.error
OPT = ["deepDive", "currentForm", "physiology", "goalImpact", "conclusion", "highlights", "prediction5k", "plan", "stravaText"]
REQ = ["activityId", "date", "name", "summary", "wentWell", "toImprove", "formImpact"]
def env():
    path = os.getenv("RENDER_ENV_FILE", ".env.render")
    if not os.path.exists(path): return
    for l in open(path):
        if "=" in l and not l.startswith("#"):
            k, v = l.strip().split("=", 1); os.environ.setdefault(k, v.strip('"\''))
def main():
    if len(sys.argv) != 2: sys.exit(__doc__)
    d = json.load(sys.stdin if sys.argv[1] == "-" else open(sys.argv[1], encoding="utf-8"))
    if "predictions5k" in d and "activityId" not in d:  # backfill the Grok 5 km series
        d = {"predictions5k": d["predictions5k"]}
    else:
        d = None or d
    miss = [] if "predictions5k" in d else [k for k in REQ if d.get(k) in (None, "")]
    if miss: sys.exit(f"missing fields: {miss}")
    if "predictions5k" not in d:
        d = {k: d[k] for k in REQ + OPT if d.get(k) not in (None, "")}
        d["activityId"] = int(d["activityId"])
    env()
    url = os.environ["RENDER_URL"].rstrip("/") + "/api/analyses"
    r = urllib.request.Request(url, json.dumps(d, ensure_ascii=False).encode(), method="POST",
        headers={"Authorization": "Bearer " + os.environ["GARMIN_MCP_KEY"], "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(r, timeout=90) as resp: print(resp.status, resp.read().decode()[:500])
    except urllib.error.HTTPError as e: sys.exit(f"HTTP {e.code}: {e.read().decode()[:500]}")
if __name__ == "__main__": main()
