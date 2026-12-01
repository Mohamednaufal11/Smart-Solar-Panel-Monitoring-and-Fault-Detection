import { useCallback, useEffect, useMemo, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get, post } from './api.js'
import { DataTable } from './DataTable.jsx'

const fmt = (n, d = 5) => n == null || !Number.isFinite(Number(n)) ? '—' : Number(n).toLocaleString(undefined, { maximumFractionDigits: d })
const scoreRows = metrics => metrics ? [
  { model: 'Random Forest', MAE: metrics.baseline?.MAE_kW, RMSE: metrics.baseline?.RMSE_kW },
  { model: 'FEWRF', MAE: metrics.enhanced?.MAE_kW, RMSE: metrics.enhanced?.RMSE_kW },
] : []

const resultColumns = [
  { key: 'panel_id', label: 'Panel' }, { key: 'power_w', label: 'Actual (W)', number: true, digits: 1 },
  { key: 'predicted_w', label: 'Predicted (W)', number: true, digits: 1 }, { key: 'error_w', label: 'Error (W)', number: true, digits: 1 },
  { key: 'status', label: 'Status', render: value => <span className={`status-pill ${value === 'LOW OUTPUT' ? 'warning' : 'normal'}`}>{value}</span> },
]

export default function PredictionPage({ running }) {
  const [prediction, setPrediction] = useState(null)
  const [dataset, setDataset] = useState(null)
  const [ml, setMl] = useState({ status: { state: 'checking', message: 'Checking saved models' }, metrics: null })
  const [error, setError] = useState('')
  const [busy, setBusy] = useState(false)

  const refresh = useCallback(async () => {
    try {
      const [current, modelData, datasetInfo] = await Promise.all([get('/prediction'), get('/ml'), get('/dataset')])
      setPrediction(current); setMl(modelData); setDataset(datasetInfo); setError('')
    } catch (err) { setError(err.message) }
  }, [])

  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, running ? 1200 : 4000)
    return () => clearInterval(timer)
  }, [refresh, running])

  useEffect(() => {
    if (ml.status?.state !== 'running') return
    const timer = setInterval(async () => {
      try { const latest = await get('/ml'); setMl(latest); if (latest.status?.state !== 'running') { setBusy(false); refresh() } }
      catch (err) { setError(err.message) }
    }, 1200)
    return () => clearInterval(timer)
  }, [ml.status?.state, refresh])

  const begin = async operation => {
    try { setBusy(true); setMl(await post(`/ml/${operation}`, {})); setError('') }
    catch (err) { setError(err.message); setBusy(false) }
  }
  const metrics = ml.metrics || prediction?.metrics
  const best = metrics?.best_model
  const selected = best === 'FEWRF' ? metrics?.enhanced : metrics?.baseline
  const holdout = selected?.actual_sample_kW?.map((actual, i) => ({ index: i + 1, actual, predicted: selected.predicted_sample_kW?.[i] })) || []
  const liveTrace = prediction?.trace || []
  const liveChart = useMemo(() => liveTrace.map((row, index) => ({ tick: index + 1, ...row })), [liveTrace])
  const errorData = prediction?.panels?.map(row => ({ panel_id: row.panel_id, error_kw: (Number(row.error_w) || 0) / 1000 })) || []
  const summary = metrics ? `Dataset ${Number(metrics.dataset_rows).toLocaleString()} rows / ${metrics.panel_count} panels · train ${Number(metrics.train_size).toLocaleString()} · test ${Number(metrics.test_size).toLocaleString()} · test begins ${metrics.test_start_timestamp}` : dataset ? `Dataset ${Number(dataset.rows).toLocaleString()} rows / ${dataset.panels} panels · train/test scores appear after evaluating the original saved models.` : 'Loading dataset metadata from the project…'

  return <>
    <p className="page-subtitle">Machine Learning Performance · chronological 80/20 holdout · simulated panel data, not physical plant measurements.</p>
    <section className="panel page-toolbar prediction-toolbar">
      <button className="button primary" disabled={busy || ml.status?.state === 'running'} onClick={() => begin('train')}>Train Models</button>
      <button className="button" disabled={busy || ml.status?.state === 'running'} onClick={() => begin('evaluate')}>Evaluate Models</button>
      <button className="button" disabled={busy || ml.status?.state === 'running'} onClick={() => begin('compare')}>Compare Models</button>
      <span className={`ml-state ${ml.status?.state === 'error' ? 'error' : ''}`} aria-live="polite">{busy || ml.status?.state === 'running' ? 'Working in background… ' : ''}{ml.status?.message || 'Models unavailable'}</span>
    </section>
    {error && <div role="alert" className="notice">{error}</div>}
    <div className="prediction-note">Model: <strong>{prediction?.model || 'Loading'}</strong> · predicted array output <strong>{fmt(prediction?.predicted_array_kw, 2)} kW</strong> across {prediction?.panels?.length ?? '—'} panels · panel-level predictions summed to plant level</div>
    <section className="panel performance-summary"><div className="panel-title">MODEL PERFORMANCE COMPARISON <span>· MAE AND RMSE (kW)</span></div><p>{summary}</p>{metrics && <p>Random Forest: MAE {fmt(metrics.baseline?.MAE_kW)} kW · RMSE {fmt(metrics.baseline?.RMSE_kW)} kW · R² {fmt(metrics.baseline?.R2)} · FEWRF: MAE {fmt(metrics.enhanced?.MAE_kW)} kW · RMSE {fmt(metrics.enhanced?.RMSE_kW)} kW · R² {fmt(metrics.enhanced?.R2)} · Best by held-out RMSE: {best}</p>}</section>
    <section className="panel chart-panel prediction-chart-panel"><div className="panel-title">CHRONOLOGICAL HOLDOUT COMPARISON <span>· MAE AND RMSE (kW)</span></div><div className="chart-wrap prediction-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={scoreRows(metrics)} margin={{ top: 15, right: 20, left: 3, bottom: 5 }}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="model" stroke="#91a397" tickLine={false} axisLine={false} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} formatter={v => [`${fmt(v)} kW`]} /><Legend /><Bar dataKey="MAE" fill="#49c6d2" radius={[4,4,0,0]} /><Bar dataKey="RMSE" fill="#efbd55" radius={[4,4,0,0]} /></BarChart></ResponsiveContainer>{!metrics && <div className="chart-empty">No saved evaluation results · train or evaluate the original models to calculate scores.</div>}</div></section>
    <section className="panel chart-panel prediction-chart-panel"><div className="panel-title">PLANT ACTUAL VS PREDICTED POWER <span>· LIVE OUTPUT (kW)</span></div><div className="chart-wrap prediction-chart tall"><ResponsiveContainer width="100%" height="100%"><LineChart data={liveChart} margin={{ top: 14, right: 14, left: 4, bottom: 8 }}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="tick" stroke="#91a397" tickLine={false} axisLine={false} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} formatter={v => [`${fmt(v, 3)} kW`]} /><Legend /><Line type="monotone" dataKey="actual_kw" name="Actual" stroke="#49c6d2" strokeWidth={2} dot={false} isAnimationActive={false} /><Line type="monotone" dataKey="predicted_kw" name="Predicted" stroke="#efbd55" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>
    {holdout.length > 0 && <section className="panel chart-panel prediction-chart-panel"><div className="panel-title">HELD-OUT TEST SAMPLE <span>· {best} · ACTUAL VS PREDICTED</span></div><div className="chart-wrap prediction-chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={holdout}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="index" stroke="#91a397" tickLine={false} axisLine={false} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} /><Legend /><Line type="monotone" dataKey="actual" name="Actual" stroke="#49c6d2" strokeWidth={2} dot={false} isAnimationActive={false} /><Line type="monotone" dataKey="predicted" name="Predicted" stroke="#efbd55" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>}
    <section className="panel chart-panel prediction-chart-panel"><div className="panel-title">PREDICTION ERROR BY PANEL <span>· ACTUAL − PREDICTED (kW)</span></div><div className="chart-wrap prediction-chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={errorData} margin={{ top: 15, right: 14, left: 4, bottom: 5 }}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="panel_id" stroke="#91a397" tickLine={false} axisLine={false} interval={9} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} formatter={v => [`${fmt(v, 4)} kW`, 'Error']} /><Line type="linear" dataKey="error_kw" name="Prediction error" stroke="#ed705b" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>
    <section className="panel table-panel prediction-table"><div className="panel-title table-heading">PREDICTION RESULTS · {prediction?.panels?.length ?? 0} PANELS</div><DataTable rows={prediction?.panels || []} columns={resultColumns} label="Prediction results by panel" /></section>
  </>
}
