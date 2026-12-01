# Solar Power Plant Digital Twin — Web Version

This is a browser version of the existing PySide6 solar plant application. The web UI has the same dark green/near-black styling and 12 navigation pages. Its telemetry and calculations come from the project's simulator, ML modules, historical archive, and weather service.

## Open the app locally

The frontend production build is served by FastAPI. From PowerShell:

```powershell
cd C:\Users\Admin\Desktop\miniproject\web_demo
.\.venv\Scripts\python.exe -m uvicorn backend.solar_web.main:app --host 127.0.0.1 --port 8000
```

Open [http://localhost:8000](http://localhost:8000). Stop the server with **Ctrl+C**.

On the first start, the backend creates `web_demo/data/solar_web.db` as a separate copy of the desktop SQLite database and copies saved model artifacts into `web_demo/data/models`. These web copies are ignored by Git. The desktop database and model files are not written by the web service.

## Set up from a fresh checkout

From `web_demo` in PowerShell:

```powershell
py -3.13 -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r backend\requirements.txt
npm --prefix frontend ci
npm --prefix frontend run build
.\.venv\Scripts\python.exe -m uvicorn backend.solar_web.main:app --host 127.0.0.1 --port 8000
```

Then open [http://localhost:8000](http://localhost:8000). The project requires the parent project's `database`, `data`, `machine_learning`, `models`, `simulation`, and `weather` directories to retain the original desktop logic and resources.

### Frontend development mode

Use a second PowerShell window after starting FastAPI:

```powershell
cd C:\Users\Admin\Desktop\miniproject\web_demo\frontend
npm run dev
```

Open [http://127.0.0.1:5173](http://127.0.0.1:5173). Vite proxies API and WebSocket requests to FastAPI on port 8000.

## Pages

1. Overview Dashboard — shared live simulator state, metrics, power trend, and simulation controls.
2. Solar Plant Array — 100 live or historical panels with panel details.
3. Live Monitoring — searchable/filterable current readings.
4. Power Prediction — model status, actual/predicted traces, saved evaluation, and per-panel output.
5. Fault Detection — original rule-based assessment and saved Isolation Forest anomalies.
6. Maintenance Management — live and historical assessment, filters, and work-order completion.
7. Historical Analysis — existing archive summaries, trends, and panel filters.
8. Weather Information — live Open-Meteo current conditions and forecast, with city lookup.
9. Revenue & Financial Analytics — simulator or historical totals using the existing finance formulas.
10. Performance Reports — source-data summary and CSV/PDF exports.
11. Dataset & ML Models — original dataset sample, saved model status, training and evaluation.
12. Settings — site label and weather coordinates for the web session.

Weather values are explicitly identified as live external weather. Plant readings are simulator data. If an ML artifact is unavailable, prediction uses the existing engineering estimate and labels that fallback; it does not display invented accuracy scores.

## Tests

```powershell
cd C:\Users\Admin\Desktop\miniproject\web_demo
.\.venv\Scripts\python.exe -m pytest backend\tests -q
npm --prefix frontend run build
```

## Deployment preparation

See [DEPLOYMENT.md](DEPLOYMENT.md) for the Docker build and persistent web-data volume setup. No deployment or GitHub push has been performed.
