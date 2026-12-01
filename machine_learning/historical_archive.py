"""Separate, persistent archive for one completed synthetic demonstration month.

This module never reads from or writes to the live simulation dataset/database.
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

PANELS = 100


def previous_month_bounds(reference_date=None):
    today = pd.Timestamp(reference_date or pd.Timestamp.now().date()).normalize()
    this_month = today.replace(day=1)
    end_exclusive = this_month
    start = (this_month - pd.DateOffset(months=1)).normalize()
    return start, end_exclusive - pd.Timedelta(hours=1)


def generate_previous_month(path, reference_date=None, seed=202610):
    """Create a clearly labelled synthetic archive for the completed prior month."""
    path = Path(path)
    start, end = previous_month_bounds(reference_date)
    times = pd.date_range(start=start, end=end, freq='h')
    rng = np.random.default_rng(seed)
    panel_eff = rng.uniform(.185, .218, PANELS)
    # A modest long tail models some panels with persistent soiling or shading.
    panel_loss = np.clip(rng.beta(1.5, 24, PANELS), 0, .28)
    previous = np.zeros(PANELS, dtype=float)
    rows = []

    for ts in times:
        hour = ts.hour
        sun = max(0.0, np.sin(np.pi * (hour - 6) / 12))
        ambient = 22 + 7 * np.sin(2 * np.pi * (hour - 8) / 24) + rng.normal(0, 1.4)
        cloud = float(np.clip(rng.beta(2, 5), 0, .95)) if sun else 0.0
        wind = float(np.clip(rng.normal(2.4, 1.1), 0, 9))
        humidity = float(np.clip(68 - 20 * sun + rng.normal(0, 7), 20, 98))
        irradiance = max(0.0, 1000 * sun * (1 - cloud) + rng.normal(0, 18))
        for index in range(PANELS):
            panel_num = index + 1
            panel_id = f'P{panel_num:03}'
            actual_irr = irradiance * (1 - panel_loss[index])
            temp = ambient + actual_irr * .026 - wind * .45 + rng.normal(0, 1.5)
            expected_kw = max(0.0, actual_irr * panel_eff[index] * (1 - .004 * (temp - 25)) / 1000)
            fault = bool(rng.random() < .0065 and sun > .2)
            power_kw = expected_kw * rng.uniform(.28, .65) if fault else expected_kw
            power_kw = max(0.0, power_kw + rng.normal(0, .018))
            voltage = 0.0 if actual_irr < 10 else 38 + actual_irr * .004 + rng.normal(0, .8)
            current = 0.0 if voltage == 0 else power_kw * 1000 / voltage
            power_w = power_kw * 1000
            efficiency = power_w / actual_irr * 100 if actual_irr > 0 else 0.0
            condition = 'FAULT' if fault else ('WARNING' if panel_loss[index] >= .12 else 'NORMAL')
            rows.append((ts.isoformat(sep=' '), panel_id, round(actual_irr, 2), round(temp, 2),
                         round(ambient, 2), round(humidity, 2), round(wind, 2), round(cloud * 100, 2),
                         round(voltage, 2), round(current, 3), round(power_kw, 5), round(power_w, 3),
                         round(efficiency, 3), int(fault), condition, round(expected_kw, 5),
                         round(power_kw, 5), panel_num, hour, np.sin(2 * np.pi * hour / 24),
                         np.cos(2 * np.pi * hour / 24), round(previous[index], 5),
                         round(actual_irr * (1 - .004 * (temp - 25)), 3), 'SYNTHETIC_DEMO'))
            previous[index] = power_kw

    columns = ['timestamp', 'panel_id', 'irradiance', 'panel_temp', 'ambient_temp', 'humidity',
               'wind_speed', 'cloud_cover', 'voltage', 'current', 'power_kw', 'power_w',
               'efficiency_pct', 'fault_status', 'condition', 'expected_power_kw', 'energy_kwh',
               'panel_num', 'hour', 'hour_sin', 'hour_cos', 'history_power', 'irr_temp', 'source_type']
    frame = pd.DataFrame(rows, columns=columns)
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)
    metadata = {
        'period_start': start.strftime('%Y-%m-%d'),
        'period_end': end.strftime('%Y-%m-%d'),
        'days': int((end.normalize() - start.normalize()).days + 1),
        'panel_count': PANELS,
        'rows': int(len(frame)),
        'sampling_interval': '1 hour',
        'source': 'Synthetic demonstration data generated because no complete previous-month meter archive was present.',
        'is_physical_telemetry': False,
        'seed': seed,
        'energy_definition': 'energy_kwh = hourly average power_kw × 1 hour',
        'archive_version': 4,
    }
    path.with_suffix('.metadata.json').write_text(json.dumps(metadata, indent=2), encoding='utf-8')
    return frame, metadata


def load_or_create_previous_month(path, reference_date=None):
    path = Path(path)
    start, end = previous_month_bounds(reference_date)
    metadata_path = path.with_suffix('.metadata.json')
    if path.exists() and metadata_path.exists():
        try:
            metadata = json.loads(metadata_path.read_text(encoding='utf-8'))
            frame = pd.read_csv(path)
            expected_rows = int((end - start).total_seconds() // 3600 + 1) * PANELS
            valid = (metadata.get('period_start') == start.strftime('%Y-%m-%d')
                     and metadata.get('period_end') == end.strftime('%Y-%m-%d')
                     and metadata.get('archive_version') == 4
                     and len(frame) == expected_rows
                     and frame.panel_id.nunique() == PANELS
                     and frame.groupby('timestamp').panel_id.nunique().eq(PANELS).all())
            if valid:
                return frame, metadata
        except (OSError, ValueError, KeyError, json.JSONDecodeError, pd.errors.ParserError):
            pass
    return generate_previous_month(path, reference_date)


def summarize_panels(frame, period='month'):
    """Aggregate actual archive samples and derive condition from their records."""
    if frame.empty:
        return pd.DataFrame()
    d = frame.copy()
    d['expected_power_kw'] = d.get('expected_power_kw', d.power_kw)
    rows = []
    for panel_id, group in d.groupby('panel_id', sort=True):
        actual_energy = float(group.energy_kwh.sum())
        expected_energy = float(group.expected_power_kw.sum())
        ratio = actual_energy / max(expected_energy, .001)
        faults = int(group.fault_status.sum())
        if period == 'day':
            fault_condition = faults >= 1
            warning_condition = ratio < .86 or faults >= 1 or (group.condition == 'WARNING').mean() >= .5
            maintenance = ratio < .82 or faults >= 2
        else:
            fault_condition = faults >= 6 or ratio < .70
            warning_condition = ratio < .88 or (group.condition == 'WARNING').mean() >= .5
            maintenance = ratio < .82 or faults >= 6
        condition = 'FAULT' if fault_condition else ('WARNING' if warning_condition else 'NORMAL')
        triggered = group[group.fault_status.eq(1) | group.condition.eq('WARNING')]
        rows.append({
            'panel_id': panel_id,
            'energy_kwh': actual_energy,
            'average_power_w': float(group.power_w.mean()),
            'power_w': float(group.power_w.mean()),
            'maximum_power_w': float(group.power_w.max()),
            'minimum_power_w': float(group.power_w.min()),
            'average_temp_c': float(group.panel_temp.mean()),
            'voltage_v': float(group.voltage.mean()),
            'voltage': float(group.voltage.mean()),
            'current_a': float(group.current.mean()),
            'current': float(group.current.mean()),
            'efficiency_pct': float(group.efficiency_pct.mean()),
            'expected_power_kw': float(group.expected_power_kw.mean()),
            'actual_power_kw': float(group.power_kw.mean()),
            'condition': condition,
            'fault_status': int(condition == 'FAULT'),
            'fault_observations': faults,
            'warning_observations': int((group.condition == 'WARNING').sum()),
            'maintenance_required': bool(maintenance),
            'maintenance_reason': ('Repeated fault or sustained underperformance' if maintenance else ''),
            'maintenance_action': ('Inspect shading, soiling, panel surface, and DC connections' if maintenance else ''),
            'date_detected': str(triggered.timestamp.min()) if maintenance and not triggered.empty else '',
        })
    return pd.DataFrame(rows)


def historical_financial_summary(frame, tariff_per_kwh, operating_cost_per_kwh):
    """Apply the existing demo assumptions to archived kWh without mutating readings."""
    energy = float(frame.energy_kwh.sum()) if not frame.empty else 0.0
    daily = frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby('date').energy_kwh.sum() if not frame.empty else pd.Series(dtype=float)
    tariff = float(tariff_per_kwh)
    operating_rate = float(operating_cost_per_kwh)
    gross = energy * tariff
    operating = energy * operating_rate
    maintenance = gross * .025
    energy_loss = energy * .04
    return {
        'energy_kwh': energy,
        'average_daily_energy_kwh': float(daily.mean()) if not daily.empty else 0.0,
        'gross_revenue': gross,
        'tariff_per_kwh': tariff,
        'operating_expenses': operating,
        'operating_cost_per_kwh': operating_rate,
        'maintenance_estimate': maintenance,
        'energy_loss_kwh': energy_loss,
        'estimated_profit': gross - operating - maintenance,
        'daily_energy_kwh': daily,
    }
