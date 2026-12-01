"""Leakage-safe, chronological evaluation and training for the plant's two regressors."""
from pathlib import Path
import json
import time

import joblib
import numpy as np
import pandas as pd
from sklearn.ensemble import IsolationForest, RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error, r2_score
from sklearn.model_selection import GridSearchCV, TimeSeriesSplit

from .dataset_generator import FEATURES, N_PANELS
BASELINE_FEATURES = ['irradiance', 'panel_temp', 'ambient_temp', 'humidity', 'wind_speed', 'cloud_cover']
ANOMALY_FEATURES = FEATURES + ['power_kw']


def _temporal_split(df):
    """Hold out the newest 20% of unique timestamps; all panels at a timestamp stay together."""
    ordered = df.sort_values(['timestamp', 'panel_id']).reset_index(drop=True)
    timestamps = pd.to_datetime(ordered['timestamp'])
    cut_at = timestamps.sort_values().unique()[int(timestamps.nunique() * .8)]
    train_mask = timestamps < cut_at
    train = ordered.loc[train_mask].reset_index(drop=True)
    test = ordered.loc[~train_mask].reset_index(drop=True)
    return train, test, str(cut_at)


def _features(frame, columns=FEATURES):
    return frame[columns].replace([np.inf, -np.inf], np.nan).fillna(0)


def _score(actual, predicted):
    return {
        'MAE_kW': float(mean_absolute_error(actual, predicted)),
        'RMSE_kW': float(mean_squared_error(actual, predicted) ** .5),
        'R2': float(r2_score(actual, predicted)),
    }


def _evaluate(df, model_dir):
    model_dir = Path(model_dir)
    train, test, cutoff = _temporal_split(df)
    x_test = _features(test)
    x_baseline = _features(test, BASELINE_FEATURES)
    actual = test['power_kw'].to_numpy(dtype=float)
    results = {}
    sample_indices = np.linspace(0, len(test)-1, min(600, len(test)), dtype=int)
    for key, filename, x_eval in [('baseline', 'baseline_random_forest.joblib', x_baseline),
                                  ('enhanced', 'enhanced_random_forest.joblib', x_test)]:
        model = joblib.load(model_dir / filename)
        started = time.perf_counter()
        predicted = np.maximum(0, model.predict(x_eval))
        latency_ms = (time.perf_counter() - started) * 1000
        results[key] = {
            **_score(actual, predicted),
            'prediction_ms_per_panel': float(latency_ms / max(1, len(test))),
            'actual_sample_kW': actual[sample_indices].tolist(),
            'predicted_sample_kW': predicted[sample_indices].tolist(),
            'error_sample_kW': (actual[sample_indices] - predicted[sample_indices]).tolist(),
        }
    results['train_size'] = int(len(train))
    results['test_size'] = int(len(test))
    results['panel_count'] = int(df.panel_id.nunique())
    results['dataset_rows'] = int(len(df))
    results['test_start_timestamp'] = cutoff
    results['best_model'] = 'FEWRF' if results['enhanced']['RMSE_kW'] < results['baseline']['RMSE_kW'] else 'Random Forest'
    return results


def train_models(df, model_dir):
    """Train on the older 80%; tune with forward-chaining CV; report only newest 20% test results."""
    model_dir = Path(model_dir)
    model_dir.mkdir(parents=True, exist_ok=True)
    train, test, cutoff = _temporal_split(df)
    x_train, y_train = _features(train), train['power_kw'].to_numpy(dtype=float)
    x_baseline = _features(train, BASELINE_FEATURES)

    start = time.perf_counter()
    baseline = RandomForestRegressor(
        n_estimators=90, max_features=.9, min_samples_leaf=2,
        n_jobs=-1, random_state=42,
    ).fit(x_baseline, y_train)
    baseline_seconds = time.perf_counter() - start

    quality_weight = train['condition'].map({'NORMAL': 1.0, 'WARNING': .82, 'FAULT': .55}).fillna(.82).to_numpy()
    # Forward-chaining folds preserve timestamp order and keep one timestamp group out of each fold boundary.
    cv = TimeSeriesSplit(n_splits=3, gap=N_PANELS)
    search = GridSearchCV(
        RandomForestRegressor(max_features=.9, n_jobs=-1, random_state=43),
        {'n_estimators': [80, 130], 'max_depth': [16, None], 'min_samples_leaf': [2]},
        cv=cv, scoring='neg_mean_absolute_error', n_jobs=1, refit=True,
    )
    enhanced_start = time.perf_counter()
    search.fit(x_train, y_train, sample_weight=quality_weight)
    enhanced_seconds = time.perf_counter() - enhanced_start
    enhanced = search.best_estimator_

    normal_train = train.loc[train.fault_status.eq(0)]
    anomaly = IsolationForest(contamination=.02, n_estimators=120, max_samples='auto',
                              random_state=44, n_jobs=-1)
    anomaly_start = time.perf_counter()
    anomaly_x = _features(normal_train).copy(); anomaly_x['power_kw'] = normal_train['power_kw'].to_numpy(dtype=float)
    anomaly.fit(anomaly_x[ANOMALY_FEATURES])
    anomaly_seconds = time.perf_counter() - anomaly_start

    joblib.dump(baseline, model_dir / 'baseline_random_forest.joblib')
    joblib.dump(enhanced, model_dir / 'enhanced_random_forest.joblib')
    joblib.dump(anomaly, model_dir / 'isolation_forest.joblib')
    metadata = {
        'dataset_rows': int(len(df)), 'panel_count': int(df.panel_id.nunique()),
        'train_size': int(len(train)), 'test_size': int(len(test)),
        'test_start_timestamp': cutoff, 'baseline_features': BASELINE_FEATURES,
        'enhanced_features': FEATURES,
        'baseline_training_seconds': baseline_seconds,
        'enhanced_training_seconds': enhanced_seconds,
        'isolation_forest_training_seconds': anomaly_seconds,
        'best_params': search.best_params_,
    }
    (model_dir / 'model_metadata.json').write_text(json.dumps(metadata, indent=2))
    results = _evaluate(df, model_dir)
    results.update({
        'baseline_training_seconds': baseline_seconds,
        'enhanced_training_seconds': enhanced_seconds,
        'isolation_forest_training_seconds': anomaly_seconds,
        'best_params': search.best_params_,
    })
    (model_dir / 'evaluation_results.json').write_text(json.dumps(results, indent=2))
    return results


def evaluate_models(df, model_dir):
    """Recalculate genuine temporal holdout metrics for saved models without retraining."""
    model_dir = Path(model_dir)
    result = _evaluate(df, model_dir)
    metadata_path = model_dir / 'model_metadata.json'
    metadata = json.loads(metadata_path.read_text()) if metadata_path.exists() else {}
    result.update({
        'baseline_training_seconds': metadata.get('baseline_training_seconds'),
        'enhanced_training_seconds': metadata.get('enhanced_training_seconds'),
        'isolation_forest_training_seconds': metadata.get('isolation_forest_training_seconds'),
        'best_params': metadata.get('best_params'),
    })
    (model_dir / 'evaluation_results.json').write_text(json.dumps(result, indent=2))
    return result
