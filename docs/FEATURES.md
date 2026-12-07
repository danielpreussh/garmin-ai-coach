# Funktioner, og hvor de ligger

| Funktion | Backend | Frontend (`render_site/app.js`, samme kode i `garmin_mcp/dashboard.html`) |
|---|---|---|
| Faner (I dag, Plan & mål, Aktiviteter, Form, Resultater) | `dashboard.py` (payload) | hash-router, `renderToday`, `renderPlan`, `renderFeed`, `renderFitness`/`renderVo2max`, `renderEfforts`/`renderHistory` |
| Analyse pr. løb (kun Garmin) | `analysis_api.py`: `save_analysis`, `_validate_analysis`, `/api/analyses`; `scripts/post_analysis.py`; `scripts/activity_watch.py` | `assessRun`, analysekort i `renderFeed` |
| Strava-boks (kopier tekst) | felt `stravaText` i analysen | `stravaText`, `stravaCopy`, `copyText` |
| Intervaltabel pr. gentagelse | `race_tools.work_reps`, `dashboard.attach_interval_reps`, `compact.compact_lap` | `workReps`, `repVerdict` ("Ramte målet?") |
| Plan mod faktisk | plan fra `dashboard_data` / `analysis_api._calendar_plan` | `planVsActual` |
| Prognose med interval og procent | `race_tools.race_forecast`, `interval_estimate`, `interval_factor`, `daniels_time`, `summary`; `vo2max.py` | `renderPrimaryGoal`, `renderDevelopment` |
| Tempo ved fast puls | `race_tools.aerobic_trend` | `renderDevelopment` / Form |
| Brændstofplan | `race_tools.fuel_plan`, `dashboard_data.fueling_hint` | `renderRacePlan` |
| Hviledags-tjek | belastning/readiness fra `dashboard_data` (`training_load`, `weekly_report`) | `restDayLine` i `renderToday` |
| Grok 5 km-forudsigelse | `analysis_api.save_predictions`, `_validate_prediction` | 5 km-graf i `renderDevelopment` |
| Kryptering af siden | `export_static.py` (`encrypt_json`, `write_site`), `scripts/publish_render.py` | oplåsning i `index.html` / `app.js` |
| Timeopdatering | `scripts/render_hourly.sh`, `scripts/mirror_analyses.py` | `sw.js` |
| Garmin-workouts til uret | `workouts.py`, `scripts/garmin_workouts_sync.py` | – |
| Google Kalender (læs/skriv) | `analysis_api._google_events`, `_update_calendar_events`, `merge_with_snapshot` | plan-visning |
| Kropsdata (vægt) | `analysis_api.update_body_log`, `/api/body` | Form-fanen |
| MCP-server til AI-agent | `server.py`, `login.py` | – |

Personlige konstanter står øverst i `race_tools.py` og `dashboard_data.py` og læses fra miljøvariabler (se README).
