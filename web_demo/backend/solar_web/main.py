from __future__ import annotations

import asyncio
import sys
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request, WebSocket
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

PROJECT_ROOT = Path(__file__).resolve().parents[3]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from .api import router
from .service import PlantService


class ConnectionManager:
    def __init__(self) -> None:
        self.connections: set[WebSocket] = set()
        self.lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        async with self.lock:
            self.connections.add(websocket)

    def disconnect(self, websocket: WebSocket) -> None:
        self.connections.discard(websocket)

    async def broadcast(self, payload: dict) -> None:
        async with self.lock:
            clients = list(self.connections)
        if not clients:
            return
        results = await asyncio.gather(*(client.send_json(payload) for client in clients), return_exceptions=True)
        for client, result in zip(clients, results):
            if isinstance(result, Exception):
                self.disconnect(client)


FRONTEND_DIST = PROJECT_ROOT / "web_demo" / "frontend" / "dist"


def create_app(service_factory=PlantService) -> FastAPI:
    manager = ConnectionManager()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        service = service_factory()
        app.state.service = service
        app.state.connections = manager
        model_load = asyncio.create_task(asyncio.to_thread(service.load_saved_models))
        simulation_task = asyncio.create_task(service.simulation_loop(manager.broadcast))
        try:
            yield
        finally:
            simulation_task.cancel()
            await asyncio.gather(simulation_task, return_exceptions=True)
            await asyncio.gather(model_load, return_exceptions=True)
            service._ml_executor.shutdown(wait=False, cancel_futures=True)

    application = FastAPI(
        title="Solar Power Plant Digital Twin API",
        description="Browser adapter for the existing PySide6 simulation, models, data, and calculations.",
        version="1.0.0",
        lifespan=lifespan,
    )
    application.state.connections = manager
    application.add_middleware(
        CORSMiddleware,
        allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"],
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT"],
        allow_headers=["*"],
    )
    application.include_router(router)

    @application.get("/api/health")
    def health(request: Request):
        service = getattr(request.app.state, "service", None)
        return {"status": "ok", "database": "web copy" if service else "starting"}

    if (FRONTEND_DIST / "assets").exists():
        application.mount("/assets", StaticFiles(directory=FRONTEND_DIST / "assets"), name="assets")

    @application.get("/")
    def frontend_index():
        index = FRONTEND_DIST / "index.html"
        if index.exists():
            return FileResponse(index)
        return JSONResponse({"message": "Frontend is not built yet. Run the Vite development server in web_demo/frontend."})

    @application.get("/{path:path}")
    def frontend_routes(path: str):
        index = FRONTEND_DIST / "index.html"
        if index.exists() and not path.startswith("api/"):
            return FileResponse(index)
        return JSONResponse({"detail": "Not found"}, status_code=404)

    return application


app = create_app()
