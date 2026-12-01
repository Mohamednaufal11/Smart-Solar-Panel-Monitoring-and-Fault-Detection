"""Shared application state and adapters around the desktop project's logic."""
from __future__ import annotations

import asyncio
import json
import shutil
import sqlite3
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from database.database import PlantDB
from machine_learning.dataset_generator import FEATURES, generate_dataset
from machine_learning.fault_detection import assess
from machine_learning.historical_archive import (
    historical_financial_summary,
    load_or_create_previous_month,
    summarize_panels,
)
from machine_learning.train_prediction import evaluate_models, train_models
from simulation.plant_simulator import PlantSimulator
from weather.weather_service import current_weather, geocode_city


ROOT = Path(__file__).resolve().parents[3]
WEB_ROOT = ROOT / "web_demo"
WEB_DATA = WEB_ROOT / "data"
WEB_MODELS = WEB_DATA / "models"
SOURCE_MODELS = ROOT / "models"
SOURCE_DB = ROOT / "database" / "solar_plant.db"
PANEL_COUNT = 100
SPEED_LABELS = ("0.5×", "1×", "2×", "5×")
SPEED_INTERVALS = (2.0, 1.0, 0.5, 0.2)
SPEED_MULTIPLIERS = (0.5, 1.0, 2.0, 5.0)


def _records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    if frame is None or frame.empty:
        return []
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def _plain(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _plain(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        return float(value) if np.isfinite(value) else None
    if isinstance(value, (np.bool_,)):
        return bool(value)
    if pd.isna(value):
        return None
    return value


class PlantService:
    """One shared web simulation, backed by a separate SQLite working copy."""

    def __init__(self) -> None:
        WEB_DATA.mkdir(parents=True, exist_ok=True)
        WEB_MODELS.mkdir(parents=True, exist_ok=True)
        self.db_path = WEB_DATA / "solar_web.db"
        self._seed_database_copy()

        source_dataset = ROOT / "data" / "solar_dataset.csv"
        dataset_path = WEB_DATA / "solar_dataset.csv"
        if not dataset_path.exists() and source_dataset.exists():
            shutil.copy2(source_dataset, dataset_path)
        self.dataset = pd.read_csv(dataset_path) if dataset_path.exists() else generate_dataset(dataset_path)
        if len(self.dataset) != 72_000 or self.dataset.panel_id.nunique() != PANEL_COUNT:
            self.dataset = generate_dataset(dataset_path, days=30)
        source_history = ROOT / "data" / "previous_month.csv"
        self.historical_path = WEB_DATA / "previous_month.csv"
        if not self.historical_path.exists() and source_history.exists():
            shutil.copy2(source_history, self.historical_path)
            source_metadata = source_history.with_suffix(".metadata.json")
            if source_metadata.exists():
                shutil.copy2(source_metadata, self.historical_path.with_suffix(".metadata.json"))
        self.historical_df, self.historical_metadata = load_or_create_previous_month(self.historical_path)
        self.historical_summary = summarize_panels(self.historical_df, "month")

        self.db = PlantDB(self.db_path)
        self.lock = threading.RLock()
        self.sim = PlantSimulator()
        self.sim.running = False
        self.live_session_start = pd.Timestamp.now().isoformat(timespec="seconds")
        self.open_work_orders = set(
            self.db.query("SELECT DISTINCT panel_id FROM maintenance_records WHERE status='OPEN'").panel_id.tolist()
        )
        repaired = self.db.query(
            "SELECT DISTINCT panel_id FROM maintenance_records WHERE status='COMPLETED'"
        ).panel_id.tolist()
        self.sim.repaired_panels = {
            int(pid[1:]) for pid in repaired if isinstance(pid, str) and len(pid) == 4 and pid.startswith("P")
        }

        today = str(pd.Timestamp.now().date())
        self.total_generated_kwh = float(self.db.get_setting("total_generated_kwh", "0") or 0)
        stored_day = self.db.get_setting("today_generation_date", today)
        self.today_generated_kwh = (
            float(self.db.get_setting("today_generated_kwh", "0") or 0) if stored_day == today else 0.0
        )
        if stored_day != today:
            self.db.set_setting("today_generation_date", today)
            self.db.set_setting("today_generated_kwh", "0")

        self.speed_index = 1
        self.tariff = 6.0
        self.opex = 1.5
        self.latitude = 28.6139
        self.longitude = 77.209
        self.site_label = "Delhi demonstration site"
        self.model = None
        self.anomaly_model = None
        self.metrics = None
        self.ml_status: dict[str, Any] = {"state": "checking", "message": "Checking saved models"}
        self.ml_started_at: float | None = None
        self._ml_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="solar-ml")
        self._ml_future = None
        self.live_power_trace: list[float] = [self.sim.total_kw]
        self.live_prediction_trace: list[dict[str, float]] = []
        self.last_weather: dict[str, Any] | None = None
        self._copy_saved_models()

    def _seed_database_copy(self) -> None:
        """Create the web DB once from a SQLite-consistent snapshot of the desktop DB."""
        if self.db_path.exists() or not SOURCE_DB.exists():
            return
        temp_path = self.db_path.with_suffix(".copying")
        try:
            source_uri = SOURCE_DB.resolve().as_uri() + "?mode=ro"
            source = sqlite3.connect(source_uri, uri=True, timeout=30)
            target = sqlite3.connect(temp_path)
            try:
                source.backup(target)
            finally:
                target.close()
                source.close()
            temp_path.replace(self.db_path)
        finally:
            if temp_path.exists():
                temp_path.unlink()

    def _copy_saved_models(self) -> None:
        """Copy trained artifacts into web-owned storage; never train over desktop models."""
        for name in (
            "baseline_random_forest.joblib",
            "enhanced_random_forest.joblib",
            "isolation_forest.joblib",
            "model_metadata.json",
            "evaluation_results.json",
        ):
            source = SOURCE_MODELS / name
            target = WEB_MODELS / name
            if not target.exists() and source.exists():
                try:
                    shutil.copy2(source, target)
                except OSError:
                    # A Git LFS pointer or unavailable artifact must never masquerade as a trained model.
                    continue

    @property
    def running(self) -> bool:
        return bool(self.sim.running)

    def load_saved_models(self) -> None:
        """Load actual artifacts when present; retain a clearly labelled fallback otherwise."""
        with self.lock:
            metadata_path = WEB_MODELS / "model_metadata.json"
            result_path = WEB_MODELS / "evaluation_results.json"
            try:
                metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
                if result_path.exists():
                    self.metrics = json.loads(result_path.read_text(encoding="utf-8"))
                compatible = metadata.get("dataset_rows") == len(self.dataset) and metadata.get("panel_count") == PANEL_COUNT
                if not compatible:
                    self.ml_status = {"state": "unavailable", "message": "Saved model metadata does not match this dataset"}
                    return
                import joblib

                model_name = "enhanced_random_forest.joblib" if not self.metrics or self.metrics.get("best_model") == "FEWRF" else "baseline_random_forest.joblib"
                self.model = joblib.load(WEB_MODELS / model_name)
                self.anomaly_model = joblib.load(WEB_MODELS / "isolation_forest.joblib")
                self.ml_status = {"state": "ready", "message": "Saved models loaded", "best_model": (self.metrics or {}).get("best_model")}
            except Exception as exc:
                self.model = None
                self.anomaly_model = None
                self.ml_status = {"state": "unavailable", "message": f"Saved models could not be loaded: {type(exc).__name__}"}

    def set_simulation(self, action: str, speed: str | None = None) -> dict[str, Any]:
        with self.lock:
            if action == "start":
                self.sim.running = True
            elif action == "pause":
                self.sim.running = False
            elif action == "reset":
                # Desktop Reset pauses and resets simulator tick/readings, but keeps cumulative kWh.
                self.sim.running = False
                self.sim.reset()
                self.live_power_trace = [self.sim.total_kw]
                self.live_prediction_trace.clear()
            else:
                raise ValueError("Unknown simulation action")
            if speed is not None:
                if speed not in SPEED_LABELS:
                    raise ValueError("Speed must be one of 0.5×, 1×, 2×, or 5×")
                self.speed_index = SPEED_LABELS.index(speed)
            return self.state_unlocked()

    def tick_once(self) -> dict[str, Any]:
        with self.lock:
            previous = self.sim.readings.set_index("panel_id").power_kw.to_dict()
            self.sim.readings = self.sim.step()
            self.sim.readings["history_power"] = self.sim.readings.panel_id.map(previous)
            # One simulated second elapses per tick at each selected wall-clock interval.
            increment = self.sim.total_kw / 3600.0
            self.total_generated_kwh += increment
            self.today_generated_kwh += increment
            now = str(pd.Timestamp.now().date())
            self.db.set_setting("total_generated_kwh", f"{self.total_generated_kwh:.9f}")
            self.db.set_setting("today_generated_kwh", f"{self.today_generated_kwh:.9f}")
            self.db.set_setting("today_generation_date", now)
            self.db.append_live(self.sim.readings)
            self.live_power_trace.append(self.sim.total_kw)
            self.live_power_trace = self.live_power_trace[-90:]
            pred = self.predict_frame(self.sim.readings)
            self.live_prediction_trace.append({"actual_kw": self.sim.total_kw, "predicted_kw": float(pred.sum())})
            self.live_prediction_trace = self.live_prediction_trace[-300:]
            self._sync_live_work_orders()
            return self.state_unlocked()

    async def simulation_loop(self, publish) -> None:
        while True:
            with self.lock:
                running = self.sim.running
                interval = SPEED_INTERVALS[self.speed_index]
            await asyncio.sleep(interval if running else 0.15)
            with self.lock:
                still_running = self.sim.running
            if not still_running:
                continue
            snapshot = await asyncio.to_thread(self.tick_once)
            await publish(snapshot)

    def state(self) -> dict[str, Any]:
        with self.lock:
            return self.state_unlocked()

    def state_unlocked(self) -> dict[str, Any]:
        readings = self.sim.readings.copy()
        total_kw = float(readings.power_kw.sum())
        nominal = float((readings.irradiance * 0.204 / 1000).sum())
        efficiency = 100 * total_kw / max(nominal, 0.01)
        return {
            "timestamp": str(pd.Timestamp.now().isoformat(timespec="seconds")),
            "running": bool(self.sim.running),
            "speed": SPEED_LABELS[self.speed_index],
            "tick": int(self.sim.tick),
            "total_power_kw": total_kw,
            "today_energy_kwh": float(self.today_generated_kwh),
            "lifetime_energy_kwh": float(self.total_generated_kwh),
            "efficiency_pct": float(efficiency),
            "panels_online": int((readings.power_w > 5).sum()),
            "inverter_output_kw": total_kw * 0.965,
            "fault_count": int(readings.fault_status.sum()),
            "readings": _records(readings),
            "maintenance_panel_ids": sorted(self.open_work_orders),
            "power_trace": list(self.live_power_trace),
            "prediction_trace": list(self.live_prediction_trace),
            "weather": self.last_weather,
            "ml_status": dict(self.ml_status),
        }

    def predict_frame(self, frame: pd.DataFrame) -> np.ndarray:
        if self.model is None:
            health = frame.get("health_factor", pd.Series(1.0, index=frame.index)).astype(float).clip(lower=0.45)
            return (frame.power_kw.astype(float) / health).to_numpy()
        x = frame.copy()
        x["hour"] = x["hour"] if "hour" in x else pd.to_datetime(x.timestamp).dt.hour
        x["hour_sin"] = x["hour_sin"] if "hour_sin" in x else np.sin(2 * np.pi * x.hour / 24)
        x["hour_cos"] = x["hour_cos"] if "hour_cos" in x else np.cos(2 * np.pi * x.hour / 24)
        x["panel_num"] = x.panel_id.str[1:].astype(int)
        x["history_power"] = x.get("history_power", 0)
        x["irr_temp"] = x.irradiance * (1 - 0.004 * (x.panel_temp - 25))
        features = list(getattr(self.model, "feature_names_in_", FEATURES))
        return np.maximum(0, self.model.predict(x[features].fillna(0)))

    def anomaly_flags(self, frame: pd.DataFrame) -> np.ndarray:
        if self.anomaly_model is None:
            return np.zeros(len(frame), dtype=bool)
        x = frame.copy()
        x["hour"] = x["hour"] if "hour" in x else pd.to_datetime(x.timestamp).dt.hour
        x["hour_sin"] = x["hour_sin"] if "hour_sin" in x else np.sin(2 * np.pi * x.hour / 24)
        x["hour_cos"] = x["hour_cos"] if "hour_cos" in x else np.cos(2 * np.pi * x.hour / 24)
        x["panel_num"] = x.panel_id.str[1:].astype(int)
        x["history_power"] = x.get("history_power", 0)
        x["irr_temp"] = x.irradiance * (1 - 0.004 * (x.panel_temp - 25))
        x["power_kw"] = x.power_kw
        return self.anomaly_model.predict(x[FEATURES + ["power_kw"]].fillna(0)) < 0

    def _sync_live_work_orders(self) -> None:
        frame = self.sim.readings.copy()
        predictions = self.predict_frame(frame)
        anomalies = self.anomaly_flags(frame)
        frame["predicted_kw"] = predictions
        frame["performance_pct"] = 100 * frame.power_kw / np.maximum(predictions, 0.01)
        frame["ml_anomaly"] = anomalies
        frame["maintenance_status"] = np.where(
            (frame.fault_status == 1) | frame.ml_anomaly,
            "FAULT",
            np.where((frame.condition == "WARNING") | (frame.performance_pct < 93), "WARNING", "NORMAL"),
        )
        frame["recommendation"] = np.where(
            frame.maintenance_status == "FAULT",
            "Compare actual output to model; inspect sensor, shading and DC connection",
            np.where(frame.maintenance_status == "WARNING", "Clean panel and inspect shading/connection", "Routine inspection"),
        )
        for row in frame[frame.maintenance_status.isin(["FAULT", "WARNING"])].itertuples():
            if row.panel_id not in self.open_work_orders:
                with self.db.connect() as connection:
                    connection.execute(
                        "INSERT INTO maintenance_records(timestamp,panel_id,status,recommendation,notes) VALUES(?,?,?,?,?)",
                        (row.timestamp, row.panel_id, "OPEN", row.recommendation,
                         f"Auto-created for {row.maintenance_status.lower()} condition; output {row.power_w:.0f} W"),
                    )
                self.open_work_orders.add(row.panel_id)

    def monitoring(self, condition: str = "All panels") -> list[dict[str, Any]]:
        with self.lock:
            frame = self.sim.readings.copy()
        if condition != "All panels":
            frame = frame[frame.condition == condition.upper()]
        return _records(frame[[
            "panel_id", "power_w", "voltage", "current", "irradiance", "panel_temp", "efficiency_pct",
            "ambient_temp", "humidity", "wind_speed", "inverter_efficiency", "grid_status", "condition",
        ]])

    def prediction(self) -> dict[str, Any]:
        with self.lock:
            frame = self.sim.readings.copy()
            prediction = self.predict_frame(frame)
            panel = frame[["panel_id", "power_w"]].copy()
            panel["predicted_w"] = prediction * 1000
            panel["error_w"] = panel.power_w - panel.predicted_w
            panel["status"] = np.where(panel.error_w < -np.maximum(panel.predicted_w * 0.2, 20), "LOW OUTPUT", "NORMAL")
            note_model = "FEWRF" if self.model is not None and self.ml_status.get("best_model") == "FEWRF" else ("Random Forest" if self.model is not None else "Engineering estimate")
            return {
                "model": note_model,
                "predicted_array_kw": float(prediction.sum()),
                "actual_array_kw": float(frame.power_kw.sum()),
                "errors_kw": (frame.power_kw.to_numpy() - prediction).tolist(),
                "panels": _records(panel),
                "trace": list(self.live_prediction_trace),
                "metrics": self.metrics,
                "ml_status": dict(self.ml_status),
            }

    def faults(self) -> dict[str, Any]:
        with self.lock:
            frame = self.sim.readings.copy()
            prediction = self.predict_frame(frame)
            anomalies = self.anomaly_flags(frame)
            faults = assess(frame, prediction, anomalies)
            return {
                "detector": "Isolation Forest active" if self.anomaly_model is not None else "Isolation Forest not trained; engineering rules active",
                "anomaly_count": int(anomalies.sum()),
                "panel_count": PANEL_COUNT,
                "attention_count": len(faults),
                "rows": _plain(faults),
            }

    def maintenance(self, condition: str = "All panels", query: str = "") -> dict[str, Any]:
        with self.lock:
            self._sync_live_work_orders()
            frame = self.sim.readings.copy()
            pred = self.predict_frame(frame)
            anomalies = self.anomaly_flags(frame)
            frame["predicted_kw"] = pred
            frame["performance_pct"] = 100 * frame.power_kw / np.maximum(pred, 0.01)
            frame["ml_anomaly"] = anomalies
            frame["maintenance_status"] = np.where(
                (frame.fault_status == 1) | frame.ml_anomaly,
                "FAULT",
                np.where((frame.condition == "WARNING") | (frame.performance_pct < 93), "WARNING", "NORMAL"),
            )
            frame["recommendation"] = np.where(
                frame.maintenance_status == "FAULT",
                "Compare actual output to model; inspect sensor, shading and DC connection",
                np.where(frame.maintenance_status == "WARNING", "Clean panel and inspect shading/connection", "Routine inspection"),
            )
            statuses = {
                "Normal panels": frame.maintenance_status.eq("NORMAL"),
                "Warning panels": frame.maintenance_status.eq("WARNING"),
                "Faulty panels": frame.maintenance_status.eq("FAULT"),
                "Maintenance required": frame.maintenance_status.isin(["WARNING", "FAULT"]),
            }
            if condition in statuses:
                frame = frame[statuses[condition]]
            if query:
                frame = frame[frame.panel_id.str.contains(query.strip().upper(), regex=False)]
            frame["work_order"] = frame.panel_id.map(lambda pid: "OPEN" if pid in self.open_work_orders else "—")
            return {
                "live": _records(frame[["panel_id", "power_w", "predicted_kw", "efficiency_pct", "panel_temp", "condition", "maintenance_status", "work_order", "recommendation"]]),
                "historical": self.historical_maintenance(condition, query),
            }

    def historical_maintenance(self, condition: str = "All panels", query: str = "") -> list[dict[str, Any]]:
        data = self.historical_summary.copy()
        masks = {
            "Normal panels": data.condition.eq("NORMAL"),
            "Warning panels": data.condition.eq("WARNING"),
            "Faulty panels": data.condition.eq("FAULT"),
            "Maintenance required": data.maintenance_required,
        }
        if condition in masks:
            data = data[masks[condition]]
        if query:
            data = data[data.panel_id.str.contains(query.strip().upper(), regex=False)]
        data = data.copy()
        data["reason"] = np.where(data.maintenance_required, data.maintenance_reason, "No maintenance threshold met")
        data["maintenance_status"] = np.where(data.maintenance_required, "Review required • derived from readings", "No maintenance flagged")
        return _records(data[["panel_id", "condition", "energy_kwh", "average_power_w", "reason", "maintenance_action", "date_detected", "maintenance_status"]])

    def complete_maintenance(self, panel_id: str) -> bool:
        if panel_id not in {f"P{i:03}" for i in range(1, PANEL_COUNT + 1)}:
            return False
        with self.lock:
            if panel_id not in self.open_work_orders:
                return False
            with self.db.connect() as connection:
                connection.execute(
                    "UPDATE maintenance_records SET status='COMPLETED',notes=COALESCE(notes,'') || ' | completed by operator' WHERE panel_id=? AND status='OPEN'",
                    (panel_id,),
                )
            self.open_work_orders.discard(panel_id)
            self.sim.repaired_panels.add(int(panel_id[1:]))
            self.sim.readings = self.sim.step()
            return True

    def history(self, date: str = "Full month", condition: str = "All Panels", query: str = "", panel: str = "Entire plant") -> dict[str, Any]:
        frame = self.historical_df.copy()
        if date != "Full month":
            frame = frame[pd.to_datetime(frame.timestamp).dt.date.astype(str) == date]
            period = "day"
        else:
            period = "month"
        summary = summarize_panels(frame, period)
        full_daily = self.historical_df.assign(date=pd.to_datetime(self.historical_df.timestamp).dt.date).groupby("date").energy_kwh.sum()
        counts = summary.condition.value_counts()
        selected_energy = float(frame.energy_kwh.sum()) if not frame.empty else 0.0
        metrics = {
            "energy_kwh": selected_energy,
            "daily_average_kwh": float(full_daily.mean()) if not full_daily.empty else 0.0,
            "maximum_day_kwh": float(full_daily.max()) if not full_daily.empty else 0.0,
            "minimum_day_kwh": float(full_daily.min()) if not full_daily.empty else 0.0,
            "normal_panels": int(counts.get("NORMAL", 0)),
            "warning_panels": int(counts.get("WARNING", 0)),
            "fault_panels": int(counts.get("FAULT", 0)),
            "maintenance_review": int(summary.maintenance_required.sum()),
        }
        masks = {
            "Normal Panels": summary.condition.eq("NORMAL"),
            "Warning Panels": summary.condition.eq("WARNING"),
            "Fault Panels": summary.condition.eq("FAULT"),
            "Maintenance Required": summary.maintenance_required,
        }
        shown = summary[masks[condition]] if condition in masks else summary.copy()
        if query:
            shown = shown[shown.panel_id.str.contains(query.strip().upper(), regex=False)]
        table = shown[["panel_id", "energy_kwh", "average_power_w", "average_temp_c", "efficiency_pct", "condition", "maintenance_required"]].copy()
        table["maintenance_required"] = np.where(shown.maintenance_required, "REVIEW", "—")

        daily = frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby("date").energy_kwh.sum()
        top = shown.sort_values("energy_kwh", ascending=False).head(10)
        panel_id = panel if panel != "Entire plant" else (shown.panel_id.iloc[0] if not shown.empty else "P001")
        panel_data = frame[frame.panel_id == panel_id].sort_values("timestamp")
        trends = frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby("date").agg(
            warnings=("condition", lambda s: int((s == "WARNING").sum())), faults=("fault_status", "sum")
        )
        maintenance = frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby(["date", "panel_id"]).agg(
            energy=("energy_kwh", "sum"),
            expected=("expected_power_kw", "sum"),
            faults=("fault_status", "sum"),
        ).reset_index()
        maintenance["review"] = (maintenance.energy / np.maximum(maintenance.expected, 0.001) < 0.82) | (maintenance.faults >= 2)
        review_by_day = maintenance.groupby("date").review.sum()
        return {
            "metadata": self.historical_metadata,
            "metrics": metrics,
            "rows": _records(table),
            "charts": {
                "daily": [{"date": str(k), "energy_kwh": float(v)} for k, v in daily.items()],
                "compare": _records(top[["panel_id", "energy_kwh"]]),
                "panel": _records(panel_data[["timestamp", "power_kw"]]),
                "expected": _records(panel_data[["timestamp", "expected_power_kw", "power_kw"]]),
                "efficiency": _records(shown.sort_values("efficiency_pct", ascending=False).head(10)[["panel_id", "efficiency_pct"]]),
                "faults": [{"date": str(k), "warnings": int(v.warnings), "faults": int(v.faults)} for k, v in trends.iterrows()],
                "temperature": [{"date": str(k), "temperature_c": float(v)} for k, v in frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby("date").panel_temp.mean().items()],
                "maintenance": [{"date": str(k), "reviews": int(v)} for k, v in review_by_day.items()],
            },
            "record_count": len(frame),
            "period_start": self.historical_metadata.get("period_start"),
            "period_end": self.historical_metadata.get("period_end"),
        }

    def array_history(self, date: str = "Full month", condition: str = "All panels") -> dict[str, Any]:
        month = self.historical_metadata["period_start"][:7]
        month_data = self.historical_df[pd.to_datetime(self.historical_df.timestamp).dt.strftime("%Y-%m") == month].copy()
        if date == "Full month":
            display = summarize_panels(month_data, "month")
            title = f"{month} MONTHLY ENERGY"
            energy = float(display.energy_kwh.sum()) if not display.empty else 0.0
            plant_kw = float(display.power_w.sum() / 1000) if not display.empty else 0.0
            trend = month_data.assign(date=pd.to_datetime(month_data.timestamp).dt.date).groupby("date").energy_kwh.sum().tail(90)
        else:
            display_frame = month_data[pd.to_datetime(month_data.timestamp).dt.date.astype(str) == date].copy()
            display = summarize_panels(display_frame, "day")
            title = f"{date} DAILY ENERGY"
            energy = float(display.energy_kwh.sum()) if not display.empty else 0.0
            plant_kw = float(display.power_w.sum() / 1000) if not display.empty else 0.0
            trend = display_frame.groupby("timestamp").energy_kwh.sum().tail(90)
        if condition == "Normal panels":
            display = display[display.condition == "NORMAL"]
        elif condition == "Warning panels":
            display = display[display.condition == "WARNING"]
        elif condition == "Fault panels":
            display = display[display.condition == "FAULT"]
        elif condition == "Maintenance required":
            display = display[display.maintenance_required]
        return {
            "metadata": self.historical_metadata,
            "title": title,
            "energy_kwh": energy,
            "power_kw": plant_kw,
            "trend": [{"time": str(k), "value": float(v)} for k, v in trend.items()],
            "panels": _records(display),
            "maintenance_ids": display.loc[display.maintenance_required, "panel_id"].tolist(),
        }

    def panel_detail(self, panel_id: str, historical: bool = False, date: str = "Full month") -> dict[str, Any]:
        if panel_id not in {f"P{i:03}" for i in range(1, PANEL_COUNT + 1)}:
            raise ValueError("Unknown panel")
        with self.lock:
            if not historical:
                frame = self.sim.readings[self.sim.readings.panel_id == panel_id].copy()
                r = frame.iloc[0]
                prediction = float(self.predict_frame(self.sim.readings)[int(panel_id[1:]) - 1])
                start = self.live_session_start
                records = self.db.query(
                    "SELECT timestamp,power_kw FROM panel_readings WHERE panel_id=? AND timestamp>=? ORDER BY timestamp",
                    (panel_id, start),
                )
                day_records = records[pd.to_datetime(records.timestamp).dt.date == pd.Timestamp.now().date()] if not records.empty else records
                month_records = records[pd.to_datetime(records.timestamp).dt.strftime("%Y-%m") == pd.Timestamp.now().strftime("%Y-%m")] if not records.empty else records
                view = self.db.query(
                    "SELECT timestamp,power_kw,fault_status,condition,panel_temp FROM panel_readings WHERE panel_id=? AND timestamp>=? ORDER BY timestamp",
                    (panel_id, start),
                )
                status = "FAULT" if int(r.fault_status) else ("WARNING" if r.condition == "WARNING" else "NORMAL")
                maintenance = self.db.query("SELECT timestamp,status,recommendation,notes FROM maintenance_records WHERE panel_id=? ORDER BY timestamp DESC", (panel_id,))
                values = {
                    "view": "LIVE", "panel_id": panel_id, "status": status,
                    "power_w": float(r.power_w), "expected_w": prediction * 1000,
                    "voltage_v": float(r.voltage), "current_a": float(r.current),
                    "irradiance": float(r.irradiance), "temperature_c": float(r.panel_temp),
                    "efficiency_pct": float(r.efficiency_pct),
                    "daily_energy_kwh": self._energy_kwh(day_records),
                    "session_month_energy_kwh": self._energy_kwh(month_records),
                    "warnings": int((view.condition == "WARNING").sum()) if not view.empty else 0,
                    "faults": int(view.fault_status.sum()) if not view.empty else 0,
                    "maintenance_status": "OPEN" if panel_id in self.open_work_orders else ("COMPLETED" if not maintenance.empty else "No work orders"),
                    "maintenance_note": "No live work orders on record." if maintenance.empty else str(maintenance.iloc[0].recommendation or maintenance.iloc[0].notes or "No notes"),
                    "history": _records(view.tail(300)),
                }
                return values

        all_panel = self.historical_df[self.historical_df.panel_id == panel_id].copy()
        period = self.historical_df if date == "Full month" else self.historical_df[pd.to_datetime(self.historical_df.timestamp).dt.date.astype(str) == date]
        history = period[period.panel_id == panel_id].copy().sort_values("timestamp")
        if history.empty:
            raise ValueError("No archived readings for the selected panel and date")
        summary = summarize_panels(history, "month" if date == "Full month" else "day").iloc[0]
        month_summary = self.historical_summary[self.historical_summary.panel_id == panel_id].iloc[0]
        return {
            "view": f"HISTORICAL • {self.historical_metadata['period_start']} to {self.historical_metadata['period_end']}" if date == "Full month" else f"HISTORICAL • {date}",
            "panel_id": panel_id, "status": str(summary.condition),
            "power_w": float(history.power_w.iloc[-1]), "average_power_w": float(history.power_w.mean()),
            "maximum_power_w": float(history.power_w.max()), "minimum_power_w": float(history.power_w.min()),
            "expected_w": float(history.expected_power_kw.iloc[-1]) * 1000,
            "voltage_v": float(history.voltage.mean()), "current_a": float(history.current.mean()),
            "irradiance": float(history.irradiance.mean()), "temperature_c": float(history.panel_temp.mean()),
            "efficiency_pct": float(history.efficiency_pct.mean()),
            "daily_energy_kwh": float(history.energy_kwh.sum()) if date != "Full month" else float(history.groupby(pd.to_datetime(history.timestamp).dt.date).energy_kwh.sum().iloc[-1]),
            "session_month_energy_kwh": float(all_panel.energy_kwh.sum()),
            "warnings": int((history.condition == "WARNING").sum()), "faults": int(history.fault_status.sum()),
            "maintenance_status": "Review required (derived from readings)" if bool(month_summary.maintenance_required) else "No maintenance threshold met",
            "maintenance_note": "No historical work-order log was available; this is a read-only assessment from archived readings.",
            "history": _records(history),
        }

    @staticmethod
    def _energy_kwh(frame: pd.DataFrame) -> float:
        if len(frame) < 2:
            return 0.0
        data = frame[["timestamp", "power_kw"]].copy()
        data["timestamp"] = pd.to_datetime(data.timestamp, errors="coerce")
        data = data.dropna().sort_values("timestamp")
        if data.empty:
            return 0.0
        interval = data.timestamp.shift(-1) - data.timestamp
        typical = interval.dropna().dt.total_seconds().median()
        if pd.isna(typical) or typical <= 0:
            typical = 3600.0
        hours = interval.dt.total_seconds().fillna(typical).clip(lower=0, upper=max(typical * 2, typical)) / 3600
        return float((data.power_kw.clip(lower=0) * hours).sum())

    def finance(self, period: str, tariff: float, operating_rate: float) -> dict[str, Any]:
        if period == "month":
            summary = historical_financial_summary(self.historical_df, tariff, operating_rate)
            daily = summary["daily_energy_kwh"]
            return {
                "period": "month", "energy_kwh": summary["energy_kwh"],
                "daily_average_kwh": summary["average_daily_energy_kwh"],
                "gross_revenue": summary["gross_revenue"],
                "operating_expenses": summary["operating_expenses"],
                "maintenance_estimate": summary["maintenance_estimate"],
                "energy_loss_kwh": summary["energy_loss_kwh"],
                "energy_loss_value": summary["energy_loss_kwh"] * tariff,
                "estimated_profit": summary["estimated_profit"],
                "daily": [{"date": str(k), "energy_kwh": float(v), "gross_revenue": float(v) * tariff} for k, v in daily.items()],
                "tariff": tariff, "operating_rate": operating_rate,
            }
        with self.lock:
            energy = self.total_generated_kwh
            daily = self.today_generated_kwh
            gross = energy * tariff
            operating = energy * operating_rate
            maintenance = gross * 0.025
            lost_energy = energy * 0.04
            return {
                "period": "live", "energy_kwh": energy, "daily_energy_kwh": daily,
                "gross_revenue": gross, "operating_expenses": operating,
                "maintenance_estimate": maintenance, "energy_loss_kwh": lost_energy,
                "energy_loss_value": lost_energy * tariff,
                "estimated_profit": gross - operating - maintenance,
                "trace": list(self.live_power_trace), "tariff": tariff, "operating_rate": operating_rate,
            }

    def dashboard(self) -> dict[str, Any]:
        snapshot = self.state()
        return {k: snapshot[k] for k in (
            "timestamp", "running", "speed", "total_power_kw", "today_energy_kwh", "lifetime_energy_kwh",
            "efficiency_pct", "panels_online", "inverter_output_kw", "fault_count", "power_trace", "weather",
        )}

    def dataset_preview(self) -> dict[str, Any]:
        return {"rows": int(len(self.dataset)), "panels": int(self.dataset.panel_id.nunique()), "columns": list(self.dataset.columns), "sample": _records(self.dataset.head(15))}

    def ml_results(self) -> dict[str, Any]:
        return {"status": dict(self.ml_status), "metrics": self.metrics, "model_dir": "web_demo/data/models"}

    def _run_ml_operation(self, operation: str) -> dict[str, Any]:
        try:
            if operation == "train":
                result = train_models(self.dataset, WEB_MODELS)
                import joblib

                name = "enhanced_random_forest.joblib" if result["best_model"] == "FEWRF" else "baseline_random_forest.joblib"
                model = joblib.load(WEB_MODELS / name)
                anomaly = joblib.load(WEB_MODELS / "isolation_forest.joblib")
                with self.lock:
                    self.model, self.anomaly_model, self.metrics = model, anomaly, result
                    self.ml_status = {"state": "ready", "message": "Training complete", "best_model": result["best_model"]}
            elif operation == "evaluate":
                result = evaluate_models(self.dataset, WEB_MODELS)
                with self.lock:
                    self.metrics = result
                    self.ml_status = {"state": "ready", "message": "Evaluation complete", "best_model": result["best_model"]}
            elif operation == "compare":
                if not self.metrics:
                    raise RuntimeError("Evaluate the saved models before comparison")
                import joblib

                name = "enhanced_random_forest.joblib" if self.metrics["best_model"] == "FEWRF" else "baseline_random_forest.joblib"
                model = joblib.load(WEB_MODELS / name)
                with self.lock:
                    self.model = model
                    self.ml_status = {"state": "ready", "message": f"Selected {self.metrics['best_model']}", "best_model": self.metrics["best_model"]}
                result = self.metrics
            else:
                raise ValueError("Unknown ML operation")
            with self.lock:
                self.live_prediction_trace.clear()
            return result
        except Exception as exc:
            with self.lock:
                self.ml_status = {"state": "error", "message": f"{operation.title()} failed: {type(exc).__name__}"}
            raise

    def start_ml_operation(self, operation: str) -> dict[str, Any]:
        if operation not in {"train", "evaluate", "compare"}:
            raise ValueError("Unknown ML operation")
        with self.lock:
            if self._ml_future is not None and not self._ml_future.done():
                raise RuntimeError("Another model job is already running")
            self.ml_status = {"state": "running", "operation": operation, "message": f"{operation.title()} running"}
            self.ml_started_at = time.time()
            self._ml_future = self._ml_executor.submit(self._run_ml_operation, operation)
            return dict(self.ml_status)

    def settings(self) -> dict[str, Any]:
        return {"site_label": self.site_label, "latitude": self.latitude, "longitude": self.longitude}

    def update_settings(self, site_label: str, latitude: float, longitude: float) -> dict[str, Any]:
        self.site_label = site_label
        self.latitude = latitude
        self.longitude = longitude
        return self.settings()

    def get_weather(self) -> dict[str, Any]:
        try:
            data = current_weather(self.latitude, self.longitude)
            with self.lock:
                self.last_weather = data
            try:
                with self.db.connect() as connection:
                    connection.execute("INSERT INTO weather_records VALUES(?,?)", (data["time"], json.dumps(data)))
            except Exception:
                pass
            return data
        except Exception:
            raise

    def search_city(self, name: str) -> dict[str, Any]:
        place = geocode_city(name)
        self.latitude = float(place["latitude"])
        self.longitude = float(place["longitude"])
        return {**place, "weather": self.get_weather()}

    def export_report(self, kind: str) -> pd.DataFrame:
        if kind == "Daily generation":
            return self.dataset.groupby(pd.to_datetime(self.dataset.timestamp).dt.date).agg(
                energy_kwh=("power_kw", "sum"), avg_temp=("panel_temp", "mean"), faults=("fault_status", "sum")
            ).reset_index(names="date")
        if kind == "Panel performance":
            return self.dataset.groupby("panel_id").agg(
                energy_kwh=("power_kw", "sum"), average_power_kw=("power_kw", "mean"),
                max_temperature_c=("panel_temp", "max"), fault_observations=("fault_status", "sum"),
            ).reset_index()
        if kind == "Fault observations":
            return self.dataset[self.dataset.fault_status == 1][["timestamp", "panel_id", "power_kw", "irradiance", "panel_temp", "condition"]].copy()
        if kind == "Maintenance assessment":
            with self.lock:
                frame = self.sim.readings.copy()
            pred = self.predict_frame(frame)
            frame["predicted_kw"] = pred
            frame["performance_pct"] = 100 * frame.power_kw / np.maximum(pred, 0.01)
            frame["maintenance_status"] = np.where(frame.performance_pct < 80, "NEEDS INSPECTION", np.where(frame.performance_pct < 93, "MONITOR", "GOOD"))
            return frame[["panel_id", "power_kw", "predicted_kw", "performance_pct", "panel_temp", "maintenance_status"]]
        if kind == "Financial summary":
            with self.lock:
                kwh = self.total_generated_kwh
            gross = kwh * self.tariff
            operating = kwh * self.opex
            return pd.DataFrame([{
                "cumulative_generation_kwh": kwh, "tariff_per_kwh": self.tariff,
                "gross_revenue_estimate": gross, "operating_cost_estimate": operating,
                "net_estimate": gross - operating - gross * 0.025,
            }])
        if kind == "ML evaluation":
            return pd.DataFrame([
                {"model": "Baseline Random Forest", **(self.metrics or {}).get("baseline", {})},
                {"model": "FEWRF", **(self.metrics or {}).get("enhanced", {})},
            ])
        raise ValueError("Unknown report type")

    def report_summary(self) -> dict[str, Any]:
        daily = self.dataset.assign(date=pd.to_datetime(self.dataset.timestamp).dt.date).groupby("date").power_kw.sum()
        panels = self.dataset.groupby("panel_id").power_kw.mean().sort_values(ascending=False)
        return {
            "dataset_rows": int(len(self.dataset)),
            "panel_count": int(self.dataset.panel_id.nunique()),
            "mean_power_kw": float(self.dataset.power_kw.mean()),
            "fault_observations": int(self.dataset.fault_status.sum()),
            "daily": [{"date": str(day), "energy_kwh": float(power)} for day, power in daily.items()],
            "top": [{"panel_id": str(panel), "average_power_kw": float(power)} for panel, power in panels.head(5).items()],
            "lowest": [{"panel_id": str(panel), "average_power_kw": float(power)} for panel, power in panels.tail(5).items()],
        }
