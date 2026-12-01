import sys
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

PROJECT_ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT))
sys.path.insert(0, str(BACKEND_ROOT))

from solar_web import service as service_module
from solar_web.main import create_app


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    test_root = tmp_path_factory.mktemp("solar-web-api")
    data_dir = test_root / "data"
    models_dir = data_dir / "models"
    source_db = test_root / "no-desktop-db.db"
    source_models = test_root / "no-models"
    old_values = {
        "WEB_DATA": service_module.WEB_DATA,
        "WEB_MODELS": service_module.WEB_MODELS,
        "SOURCE_DB": service_module.SOURCE_DB,
        "SOURCE_MODELS": service_module.SOURCE_MODELS,
    }
    service_module.WEB_DATA = data_dir
    service_module.WEB_MODELS = models_dir
    service_module.SOURCE_DB = source_db
    service_module.SOURCE_MODELS = source_models
    app = create_app(service_module.PlantService)
    try:
        with TestClient(app) as test_client:
            yield test_client
    finally:
        for name, value in old_values.items():
            setattr(service_module, name, value)


def test_dashboard_uses_shared_live_state(client):
    response = client.get("/api/dashboard")
    assert response.status_code == 200
    payload = response.json()
    assert payload["running"] is False
    assert payload["panels_online"] <= 100
    assert payload["lifetime_energy_kwh"] >= 0
    assert len(client.get("/api/state").json()["readings"]) == 100


def test_all_desktop_pages_are_exposed(client):
    response = client.get("/api/pages")
    assert response.status_code == 200
    assert len(response.json()) == 12
    assert {page["id"] for page in response.json()} == {
        "dashboard", "array", "monitoring", "prediction", "faults", "maintenance",
        "history", "weather", "finance", "reports", "models", "settings",
    }


def test_array_has_100_live_and_historical_panels(client):
    live = client.get("/api/array?mode=live").json()
    assert live["mode"] == "live"
    assert len(live["state"]["readings"]) == 100
    historic = client.get("/api/array?mode=history&date=Full%20month").json()
    assert historic["mode"] == "history"
    assert len(historic["panels"]) == 100
    assert historic["metadata"]["source"]


def test_live_monitoring_filters_match_shared_readings(client):
    all_rows = client.get("/api/monitoring").json()["rows"]
    assert len(all_rows) == 100
    for condition in ("Normal", "Warning", "Fault"):
        rows = client.get("/api/monitoring", params={"condition": condition}).json()["rows"]
        assert all(row["condition"] == condition.upper() for row in rows)
    assert sum(len(client.get("/api/monitoring", params={"condition": c}).json()["rows"]) for c in ("Normal", "Warning", "Fault")) == 100


def test_prediction_page_uses_current_simulator_readings(client):
    response = client.get("/api/prediction")
    assert response.status_code == 200
    payload = response.json()
    assert len(payload["panels"]) == 100
    assert payload["predicted_array_kw"] == pytest.approx(sum(row["predicted_w"] for row in payload["panels"]) / 1000)
    assert all(row["panel_id"].startswith("P") and "power_w" in row for row in payload["panels"])
    assert client.get("/api/ml").status_code == 200


def test_fault_detection_returns_assessments_for_live_readings(client):
    payload = client.get("/api/faults").json()
    assert payload["panel_count"] == 100
    assert 0 <= payload["anomaly_count"] <= 100
    assert 0 <= payload["attention_count"] <= 100
    assert all(row["panel_id"].startswith("P") for row in payload["rows"])


def test_maintenance_live_and_history_use_web_service_data(client):
    live = client.get("/api/maintenance", params={"tab": "live"}).json()
    history = client.get("/api/maintenance", params={"tab": "history"}).json()
    assert live["tab"] == "live" and len(live["rows"]) == 100
    assert all("maintenance_status" in row and "recommendation" in row for row in live["rows"])
    assert history["tab"] == "history"
    assert all("energy_kwh" in row and "maintenance_status" in row for row in history["rows"])
    filtered = client.get("/api/maintenance", params={"tab": "live", "search": "P001"}).json()["rows"]
    assert all(row["panel_id"] == "P001" for row in filtered)


def test_historical_analysis_aggregates_existing_archive(client):
    payload = client.get("/api/history", params={"date": "Full month"}).json()
    assert payload["record_count"] > 0
    assert payload["metrics"]["energy_kwh"] > 0
    assert payload["metadata"]["source"]
    assert payload["charts"]["daily"]
    assert len(payload["rows"]) == 100
    daily = client.get("/api/history", params={"date": payload["charts"]["daily"][0]["date"]}).json()
    assert daily["record_count"] < payload["record_count"]


def test_weather_endpoint_uses_live_service_response(client, monkeypatch):
    sample = {
        "time": "2026-12-02T10:00", "temperature_2m": 24.0, "relative_humidity_2m": 55,
        "apparent_temperature": 24.4, "precipitation": 0.0, "weather_code": 1,
        "wind_speed_10m": 8.0, "is_day": 1,
        "_hourly": {"time": ["2026-12-02T10:00"], "temperature_2m": [24.0]},
        "_daily": {"time": ["2026-12-02"], "temperature_2m_min": [17.0], "temperature_2m_max": [27.0]},
        "_timezone": "Asia/Kolkata",
    }
    monkeypatch.setattr(service_module, "current_weather", lambda latitude, longitude: sample)
    response = client.get("/api/weather")
    assert response.status_code == 200
    assert response.json()["temperature_2m"] == 24.0
    assert response.json()["_timezone"] == "Asia/Kolkata"


def test_finance_periods_use_original_energy_and_cost_calculations(client):
    live = client.get("/api/finance", params={"period": "live", "tariff": 6, "operating_rate": 1.5}).json()
    assert live["gross_revenue"] == pytest.approx(live["energy_kwh"] * 6)
    assert live["operating_expenses"] == pytest.approx(live["energy_kwh"] * 1.5)
    assert live["estimated_profit"] == pytest.approx(live["gross_revenue"] - live["operating_expenses"] - live["maintenance_estimate"])
    month = client.get("/api/finance", params={"period": "month"}).json()
    assert month["energy_kwh"] > 0
    assert month["gross_revenue"] == pytest.approx(month["energy_kwh"] * month["tariff"])


def test_reports_and_dataset_endpoints_expose_source_data(client):
    summary = client.get("/api/reports/summary").json()
    assert summary["dataset_rows"] > 0
    assert summary["panel_count"] == 100
    assert summary["daily"] and summary["top"]
    dataset = client.get("/api/dataset").json()
    assert dataset["rows"] == summary["dataset_rows"]
    assert dataset["panels"] == 100 and dataset["sample"]
    csv = client.get("/api/reports", params={"kind": "Daily generation", "format": "csv"})
    assert csv.status_code == 200 and "text/csv" in csv.headers["content-type"]
    assert "energy_kwh" in csv.text.splitlines()[0]


def test_location_settings_round_trip_in_web_service(client):
    saved = client.put("/api/settings", json={"site_label": "Test site", "latitude": 40.7, "longitude": -74.0})
    assert saved.status_code == 200
    assert client.get("/api/settings").json() == saved.json()
    assert saved.json()["site_label"] == "Test site"


def test_simulation_controls_preserve_total_on_reset(client):
    service = client.app.state.service
    service.total_generated_kwh = 123.456
    assert client.post("/api/simulation", json={"action": "start", "speed": "2×"}).json()["running"] is True
    assert client.post("/api/simulation", json={"action": "pause"}).json()["running"] is False
    reset = client.post("/api/simulation", json={"action": "reset"}).json()
    assert reset["running"] is False
    assert reset["lifetime_energy_kwh"] >= 123.456
    assert reset["tick"] == 1


def test_web_database_is_separate_from_desktop_source(client):
    service = client.app.state.service
    assert service.db_path.parent == service_module.WEB_DATA
    assert service.db_path.name == "solar_web.db"
    assert service.db_path.exists()
    assert service_module.SOURCE_DB != service.db_path
