# Deployment preparation

The web application requires a Python backend, SQLite database, saved ML models, and a WebSocket connection. GitHub Pages cannot run those server features, so it is not a valid host for the working application. The repository is configured as a Render Docker web service instead.

The image includes the original Python modules, source dataset/archive, saved model artifacts, and a frontend production build generated inside the Docker build. At startup the app creates its own SQLite database at `/app/web_demo/data`; database files are excluded from the Docker build context.

## Render setup

Connect this GitHub repository in Render, create a Blueprint from the root `render.yaml`, and apply the `smart-solar-panel-demo` free web service. Render builds with the Dockerfile and health-checks `/api/health`. Once the service is linked, commits to `main` trigger redeploys.

## Build and run locally

Run these commands from the project root:

```powershell
npm --prefix web_demo/frontend ci
npm --prefix web_demo/frontend run build
docker build -f web_demo/Dockerfile -t solar-twin-web .
docker volume create solar-twin-web-data
docker run --rm -p 8000:8000 -v solar-twin-web-data:/app/web_demo/data solar-twin-web
```

Open [http://localhost:8000](http://localhost:8000). The image runs Uvicorn on port 8000. Its data volume holds the web-only database and copied/trained ML artifacts.

## Production checklist

- Use a private persistent volume mounted at `/app/web_demo/data`; do not mount the desktop database path as writable.
- If deploying on a paid plan, attach persistent storage at `/app/web_demo/data` to preserve web-owned database and model files.
- Configure platform-level access control if the application is not intended for open access.
- Configure health monitoring against `/api/health` and restart the container on failure.
- Set resource limits appropriate for model training. Training and evaluation use CPU and memory.
- Confirm Open-Meteo access from the deployment environment. Weather failure is shown as unavailable; the application does not synthesize actual weather.
- Review the source dataset, historical archive, and model artifacts for the intended audience before making the image public.
- Render free web services spin down after 15 minutes without traffic and can take about a minute to cold-start. They have ephemeral storage, so the web SQLite data is reset by restarts and idle spin-down.

No service is deployed until a Render account connects the repository and applies this Blueprint.
