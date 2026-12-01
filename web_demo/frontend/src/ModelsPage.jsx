import { useCallback, useEffect, useState } from 'react'
import { DataTable } from './DataTable.jsx'
import { get, post } from './api.js'

const columns = [
  { key: 'timestamp', label: 'Timestamp' }, { key: 'panel_id', label: 'Panel' },
  { key: 'power_kw', label: 'Power (kW)', number: true, digits: 4 }, { key: 'irradiance', label: 'Irradiance', number: true, digits: 1 },
  { key: 'panel_temp', label: 'Panel temp (°C)', number: true, digits: 1 }, { key: 'condition', label: 'Condition' },
]
const fmt = value => value == null ? '—' : Number(value).toLocaleString(undefined, { maximumFractionDigits: 5 })

export default function ModelsPage() {
  const [dataset, setDataset] = useState(null)
  const [ml, setMl] = useState(null)
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)
  const refresh = useCallback(async () => {
    try { const [data, models] = await Promise.all([get('/dataset'), get('/ml')]); setDataset(data); setMl(models); setError('') }
    catch (err) { setError(err.message) }
  }, [])
  useEffect(() => { refresh(); const timer = setInterval(refresh, 3000); return () => clearInterval(timer) }, [refresh])
  const operate = async operation => {
    try { setBusy(true); await post(`/ml/${operation}`, {}); setError(''); await refresh() }
    catch (err) { setError(err.message) } finally { setBusy(false) }
  }
  const status = ml?.status || {}
  const metrics = ml?.metrics
  return <>
    <p className="page-subtitle">Original dataset schema and saved model status. Training and evaluation run the existing Random Forest, FEWRF, and Isolation Forest modules using the web-only model folder.</p>
    {error && <div role="alert" className="notice">{error}</div>}
    <section className="panel ml-controls"><div><div className="panel-title">MODEL OPERATIONS</div><p>{status.message || 'Checking saved models…'}{status.best_model ? ` · selected ${status.best_model}` : ''}</p><small>Model artifacts are read from or written to web_demo/data/models only.</small></div><div className="ml-buttons"><button className="button primary" disabled={busy || status.state === 'running'} onClick={() => operate('train')}>Train models</button><button className="button" disabled={busy || status.state === 'running'} onClick={() => operate('evaluate')}>Evaluate saved models</button><button className="button" disabled={busy || status.state === 'running' || !metrics} onClick={() => operate('compare')}>Select best model</button></div></section>
    <div className="metric-grid four model-metrics"><section className="metric-card"><div className="metric-label">Dataset Rows</div><div className="metric-value lime">{dataset?.rows?.toLocaleString() ?? '—'}</div><div className="metric-unit">existing project dataset</div></section><section className="metric-card"><div className="metric-label">Panels</div><div className="metric-value lime">{dataset?.panels ?? '—'}</div><div className="metric-unit">unique panel identifiers</div></section><section className="metric-card"><div className="metric-label">Feature Columns</div><div className="metric-value lime">{dataset?.columns?.length ?? '—'}</div><div className="metric-unit">original dataset schema</div></section><section className="metric-card"><div className="metric-label">Best Saved Model</div><div className="metric-value green model-name">{metrics?.best_model ?? status.best_model ?? '—'}</div><div className="metric-unit">selected by held-out RMSE</div></section></div>
    <section className="panel model-scores"><div className="panel-title">CHRONOLOGICAL HOLDOUT RESULTS · ORIGINAL EVALUATION</div>{metrics ? <div className="score-grid"><div><b>Random Forest</b><span>MAE {fmt(metrics.baseline?.MAE_kW)} kW</span><span>RMSE {fmt(metrics.baseline?.RMSE_kW)} kW</span><span>R² {fmt(metrics.baseline?.R2)}</span></div><div><b>FEWRF</b><span>MAE {fmt(metrics.enhanced?.MAE_kW)} kW</span><span>RMSE {fmt(metrics.enhanced?.RMSE_kW)} kW</span><span>R² {fmt(metrics.enhanced?.R2)}</span></div></div> : <p>No evaluation metrics are saved yet. Evaluate the original model artifacts to calculate held-out scores.</p>}</section>
    <section className="panel dataset-schema"><div className="panel-title">DATASET SCHEMA · {dataset?.columns?.length ?? 0} COLUMNS</div><div className="schema-tags">{(dataset?.columns || []).map(column => <code key={column}>{column}</code>)}</div></section>
    <section className="panel table-panel"><div className="panel-title table-heading">DATASET SAMPLE · FIRST {dataset?.sample?.length ?? 0} ROWS</div><DataTable rows={dataset?.sample || []} columns={columns} rowKey="timestamp" label="Dataset sample" /></section>
  </>
}
