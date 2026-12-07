# Garmin AI Coach (skabelon)

En privat løbe-coach-app bygget på dine egne Garmin Connect-data. Repoet er en **ren kopi af koden** uden data, plan, nøgler eller personlige tal. Du indsætter dine egne værdier via miljøvariabler (se nedenfor).

## Hvad appen gør
- **Faner:** I dag (standard), Plan & mål, Aktiviteter, Form og Resultater (PWA, mørk, mobil først).
- **Analyse af hvert løb kun ud fra Garmin:** analysen bygger på det, der faktisk ligger i Garmin. Mangler et løb, siger appen det i stedet for at gætte.
- **Strava-boks:** en lille boks pr. løb ("Grok AI-analyse": plan, hvad gik godt, hvad kan forbedres). Ét tryk kopierer teksten.
- **Intervaltabel pr. gentagelse ("Ramte målet?"):** bygget af Garmins laps med tid, distance, tempo og puls og markering af gentagelser under målet, plus snit, hurtigste og langsomste.
- **Plan mod faktisk:** planlagt og faktisk distance og tempo, opvarmning og nedkøling, når planen har et pas den dag.
- **Prognose:** tidsinterval med sikkerhedsprocent for 5 km og maraton. Den blander Garmins race predictor, VDOT fra VO2 max, seneste hårde indsatser og intervaller (vægt 0,25, forsigtig omregningsfaktor) og justerer for vægt over racevægt.
- **Tempo ved fast puls:** tendens for rolige ture (aerob form).
- **Brændstofplan:** kulhydrat (g/km) og væske (ml/km) til løb.
- **Hviledags-tjek:** efter hårde pas eller ved høj belastning viser I dag, at næste dag skal være rolig.
- **Automatisk opdatering hver time** og sync af planens pas til Garmin (strukturerede workouts) og Google Kalender.

## Arkitektur
- `garmin_mcp/dashboard_data.py`: henter og normaliserer Garmin-data (aktiviteter, belastning, HRV, zoner, mål, plan).
- `garmin_mcp/dashboard.py`: bygger hele payloaden, herunder intervaller (`attach_interval_reps`) og `race_tools.summary`.
- `garmin_mcp/race_tools.py`: prognose, intervalestimat, aerob tendens og brændstofplan.
- `garmin_mcp/vo2max.py`: VDOT og VO2 max-forklaring. `garmin_mcp/workouts.py`: Garmin-workouts. `garmin_mcp/compact.py`: kompakte aktivitetsdata og laps.
- `garmin_mcp/export_static.py`: krypterer payloaden (PBKDF2 + AES-GCM) til den statiske side i `render_site/`.
- `garmin_mcp/analysis_api.py`: lille HTTP-server på Render. Den har `/health`, `/api/analyses` (GET/POST), `/api/calendar` (Google Kalender) og `/api/body`. Analyser gemmes krypteret på en `render-data`-gren i dit eget GitHub-repo.
- `garmin_mcp/server.py`: MCP-server, så en AI-agent kan læse Garmin-data.
- `render_site/`: frontend (`index.html`, `app.js`, `sw.js`). Data ligger kun krypteret, og du låser op med `DASHBOARD_PASSWORD`.

**Analyseflow:** `scripts/activity_watch.py` ser efter nye aktiviteter og kalder en webhook (din AI-agent). Agenten skriver analysen som JSON og sender den med `scripts/post_analysis.py FIL.json` til `POST /api/analyses` med `GARMIN_MCP_KEY`.

**Timejob:** `scripts/render_hourly.sh` (cron hver time) kører `scripts/publish_render.py`, spejler analyser og pusher `render_site/`, og Render udruller automatisk. `scripts/garmin_workouts_sync.py` lægger planens pas på uret.

## Miljøvariabler (kun navne)
Render (`render.yaml`): `GITHUB_REPOSITORY`, `GITHUB_DEFAULT_BRANCH`, `GITHUB_DATA_BRANCH`, `GITHUB_TOKEN`, `GARMIN_MCP_KEY`, `DASHBOARD_PASSWORD`, `GOOGLE_CALENDAR_ID`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`, `GOOGLE_REFRESH_TOKEN`, `APP_TIMEZONE`.

Timejob og scripts: `GARMINTOKENS`, `DASHBOARD_PASSWORD`, `GITHUB_PUSH_TOKEN`, `REPO_DIR`, `RENDER_URL`, `GARMIN_MCP_KEY`, `ROUTINE_WEBHOOK_URL`, `ROUTINE_WEBHOOK_KEY`, `COACH_STATE_DIR`, valgfrit `ENV_FILE`, `RENDER_ENV_FILE`, `ROUTINE_WEBHOOK_ENV_FILE`, `PLAN_PATH`, `GOALS_PATH`, `RACES_PATH`, `SHOES_PATH`, `RECORD_OVERRIDES`.

**Personlige tal (TILPAS, neutrale standardværdier i koden):**
| Variabel | Betydning | Standard |
|---|---|---|
| `MAX_HR` | din rigtige max puls | 190 |
| `EASY_HR_LIMIT` | øvre puls for rolige ture | 145 |
| `EASY_REFERENCE_HR` | puls til "tempo ved fast puls" | 150 |
| `CURRENT_WEIGHT_KG` / `RACE_WEIGHT_KG` | nuværende vægt og racevægt | 70 / 70 |
| `GOAL_5K_SECONDS` | 5 km-mål i sekunder | 1200 |
| `GOAL_MARATHON_SECONDS` | maratonmål i sekunder (brændstofplan) | 12600 |
| `GOAL_DATE` | dato for hovedløbet (YYYY-MM-DD) | 2099-01-01 |
| `RACE_COUNTDOWNS_JSON` | JSON-liste med `{"date","label","goal","later"}` | kun GOAL_DATE |

Frontenden har også nogle få tekster og datoer, der skal tilpasses. Søg efter `2099-` og "Milano" i `render_site/app.js` og `garmin_mcp/dashboard.html`. Træningsplanen er en `plan.json` (se tests/test_dashboard_plan.py for formatet), og den skal **ikke** committes (står i `.gitignore`).

## Opsætning på Render
1. Lav dit eget private GitHub-repo med denne kode. Opret en fine-grained token med kun **Contents: Read and write** til det repo (`GITHUB_TOKEN`).
2. Lokalt: `pip install .` og derefter `python -m garmin_mcp.login`, så Garmin-tokens gemmes i `GARMINTOKENS` (aldrig i repoet).
3. På Render: New, Blueprint, og vælg repoet (`render.yaml`, free plan). Ret `GITHUB_REPOSITORY` til dit repo, og udfyld de hemmelige variabler i dashboardet.
4. Google Kalender (valgfrit): opret et OAuth-klient-id, hent en refresh token med kalender-scope, og sæt `GOOGLE_*`.
5. Kør `python scripts/publish_render.py` én gang, og sæt så `scripts/render_hourly.sh` som cron-job hver time.
6. Tjek `https://<din-service>.onrender.com/health`.

Læg aldrig tokens, kodeord eller `.env` i Git.

Tests: `pip install . pytest && pytest -q`.

Se `docs/FEATURES.md` for hvilke filer og funktioner hver funktion ligger i.
