from __future__ import annotations

import io
from typing import Literal

import pandas as pd
from fastapi import APIRouter, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import Response
from pydantic import BaseModel, Field

from .service import PlantService

router = APIRouter(prefix="/api")


class SimulationCommand(BaseModel):
    action: Literal["start", "pause", "reset"]
    speed: Literal["0.5×", "1×", "2×", "5×"] | None = None


class SettingsUpdate(BaseModel):
    site_label: str = Field(default="Delhi demonstration site", max_length=120)
    latitude: float = Field(default=28.6139, ge=-90, le=90)
    longitude: float = Field(default=77.209, ge=-180, le=180)


def service_for(request) -> PlantService:
    return request.app.state.service


@router.get("/pages")
def pages():
    return [
        {"id": "dashboard", "title": "Overview Dashboard", "route": "/"},
        {"id": "array", "title": "Solar Plant Array", "route": "/array"},
        {"id": "monitoring", "title": "Live Monitoring", "route": "/monitoring"},
        {"id": "prediction", "title": "Power Prediction", "route": "/prediction"},
        {"id": "faults", "title": "Fault Detection", "route": "/faults"},
        {"id": "maintenance", "title": "Maintenance Management", "route": "/maintenance"},
        {"id": "history", "title": "Historical Analysis", "route": "/history"},
        {"id": "weather", "title": "Weather Information", "route": "/weather"},
        {"id": "finance", "title": "Revenue & Financial Analytics", "route": "/finance"},
        {"id": "reports", "title": "Performance Reports", "route": "/reports"},
        {"id": "models", "title": "Dataset & ML Models", "route": "/models"},
        {"id": "settings", "title": "Settings", "route": "/settings"},
    ]


@router.get("/state")
def get_state(request: Request):
    return service_for(request).state()


@router.get("/dashboard")
def dashboard(request: Request):
    return service_for(request).dashboard()


@router.post("/simulation")
def simulation(command: SimulationCommand, request: Request):
    try:
        return service_for(request).set_simulation(command.action, command.speed)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/array")
def array(request: Request, mode: Literal["live", "history"] = "live", date: str = "Full month", condition: str = "All panels"):
    service = service_for(request)
    return {"mode": "live", "state": service.state()} if mode == "live" else {"mode": "history", **service.array_history(date, condition)}


@router.get("/monitoring")
def monitoring(request: Request, condition: str = "All panels"):
    return {"rows": service_for(request).monitoring(condition)}


@router.get("/panels/{panel_id}")
def panel_detail(panel_id: str, request: Request, mode: Literal["live", "history"] = "live", date: str = "Full month"):
    try:
        return service_for(request).panel_detail(panel_id.upper(), mode == "history", date)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/prediction")
def prediction(request: Request):
    return service_for(request).prediction()


@router.get("/faults")
def faults(request: Request):
    return service_for(request).faults()


@router.get("/maintenance")
def maintenance(request: Request, condition: str = "All panels", search: str = "", tab: Literal["live", "history"] = "live"):
    data = service_for(request).maintenance(condition, search)
    return {"tab": tab, "rows": data["live"] if tab == "live" else data["historical"]}


@router.post("/maintenance/{panel_id}/complete")
def complete_maintenance(panel_id: str, request: Request):
    if not service_for(request).complete_maintenance(panel_id.upper()):
        raise HTTPException(status_code=404, detail="No open work order for this panel")
    return {"completed": True, "state": service_for(request).state()}


@router.get("/history")
def history(request: Request, date: str = "Full month", condition: str = "All Panels", search: str = "", panel: str = "Entire plant"):
    return service_for(request).history(date, condition, search, panel.upper() if panel != "Entire plant" else panel)


@router.get("/finance")
def finance(
    request: Request,
    period: Literal["live", "month"] = "live",
    tariff: float = Query(default=6.0, ge=0, le=1_000_000),
    operating_rate: float = Query(default=1.5, ge=0, le=10_000_000),
):
    return service_for(request).finance(period, tariff, operating_rate)


@router.get("/weather")
def weather(request: Request):
    try:
        return service_for(request).get_weather()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Weather service unavailable: {type(exc).__name__}") from exc


@router.get("/weather/search")
def weather_search(request: Request, name: str = Query(min_length=1, max_length=120)):
    try:
        return service_for(request).search_city(name.strip())
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Weather service unavailable: {type(exc).__name__}") from exc


@router.get("/settings")
def get_settings(request: Request):
    return service_for(request).settings()


@router.put("/settings")
def update_settings(settings: SettingsUpdate, request: Request):
    return service_for(request).update_settings(settings.site_label, settings.latitude, settings.longitude)


@router.get("/reports")
def report(request: Request, kind: str = Query(default="Daily generation"), format: Literal["csv", "pdf"] = "csv"):
    service = service_for(request)
    try:
        frame = service.export_report(kind)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    slug = kind.lower().replace(" ", "_")
    if format == "csv":
        output = io.StringIO()
        frame.to_csv(output, index=False)
        return Response(output.getvalue(), media_type="text/csv; charset=utf-8", headers={"Content-Disposition": f'attachment; filename="{slug}.csv"'})
    try:
        from reportlab.lib import colors
        from reportlab.lib.pagesizes import landscape, letter
        from reportlab.lib.styles import getSampleStyleSheet
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

        buffer = io.BytesIO()
        doc = SimpleDocTemplate(buffer, pagesize=landscape(letter))
        rows = [list(map(str, frame.columns))] + [[str(v) for v in row] for row in frame.itertuples(index=False, name=None)]
        table = Table(rows, repeatRows=1)
        table.setStyle(TableStyle([
            ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#254831")),
            ("TEXTCOLOR", (0, 0), (-1, 0), colors.white),
            ("GRID", (0, 0), (-1, -1), .3, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
        ]))
        doc.build([Paragraph(f"Solar Power Plant Digital Twin • {kind} • synthetic demonstration data", getSampleStyleSheet()["Title"]), Spacer(1, 12), table])
        return Response(buffer.getvalue(), media_type="application/pdf", headers={"Content-Disposition": f'attachment; filename="{slug}.pdf"'})
    except ImportError as exc:
        raise HTTPException(status_code=503, detail="PDF export dependency is unavailable") from exc


@router.get("/reports/summary")
def report_summary(request: Request):
    return service_for(request).report_summary()


@router.get("/dataset")
def dataset(request: Request):
    return service_for(request).dataset_preview()


@router.get("/ml")
def ml_status(request: Request):
    return service_for(request).ml_results()


@router.post("/ml/{operation}")
def ml_operation(operation: Literal["train", "evaluate", "compare"], request: Request):
    try:
        return service_for(request).start_ml_operation(operation)
    except RuntimeError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.websocket("/ws/live")
async def live_socket(websocket: WebSocket):
    manager = websocket.app.state.connections
    await manager.connect(websocket)
    try:
        await websocket.send_json(websocket.app.state.service.state())
        while True:
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)
