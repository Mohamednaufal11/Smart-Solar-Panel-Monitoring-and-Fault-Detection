import { useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from './api.js'

const FILTERS = ['All panels', 'Normal panels', 'Warning panels', 'Fault panels', 'Maintenance required']
const fmt = (v, digits = 2) => Number(v || 0).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })

function dateRange(start, end) {
  if (!start || !end) return []
  const values = []
  const cursor = new Date(`${start}T00:00:00Z`)
  const last = new Date(`${end}T00:00:00Z`)
  while (cursor <= last) {
    values.push(cursor.toISOString().slice(0, 10))
    cursor.setUTCDate(cursor.getUTCDate() + 1)
  }
  return values
}

function statusOf(panel) {
  if (Number(panel.fault_status) || panel.condition === 'FAULT') return 'fault'
  if (panel.condition === 'WARNING' || Number(panel.health_factor ?? 1) < 0.97) return 'warning'
  return 'normal'
}

export function PanelDetail({ detail, onClose }) {
  if (!detail) return null
  const chart = (detail.history || []).map((row, i) => ({ tick: i + 1, power: Number(row.power_kw || 0) }))
  const items = [
    ['Output', `${fmt(detail.power_w, 1)} W`], ['Expected', `${fmt(detail.expected_w, 1)} W`],
    ['Voltage', `${fmt(detail.voltage_v, 1)} V`], ['Current', `${fmt(detail.current_a, 2)} A`],
    ['Irradiance', `${fmt(detail.irradiance, 0)} W/m²`], ['Temperature', `${fmt(detail.temperature_c, 1)} °C`],
    ['Efficiency', `${fmt(detail.efficiency_pct, 1)}%`], ['Energy today', `${fmt(detail.daily_energy_kwh, 4)} kWh`],
    ['Month energy', `${fmt(detail.session_month_energy_kwh, 2)} kWh`],
  ]
  return <div className="modal-backdrop" role="presentation" onMouseDown={e => e.target === e.currentTarget && onClose()}>
    <section className="detail-modal" role="dialog" aria-modal="true" aria-labelledby="detail-title">
      <div className="detail-modal-head"><div><div className="eyebrow">{detail.view}</div><h2 id="detail-title">Panel {detail.panel_id}</h2></div><button className="icon-button" onClick={onClose} aria-label="Close panel details">×</button></div>
      <div className="detail-status">CONDITION <strong className={`status-text ${String(detail.status).toLowerCase()}`}>{detail.status}</strong></div>
      <div className="detail-metrics">{items.map(([label, value]) => <div key={label}><span>{label}</span><strong>{value}</strong></div>)}</div>
      <div className="panel chart-panel detail-chart"><div className="panel-title">SELECTED PANEL READINGS</div><div className="chart-wrap detail-chart-wrap"><ResponsiveContainer width="100%" height="100%"><LineChart data={chart}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="tick" hide /><YAxis stroke="#7f9385" tickLine={false} axisLine={false} width={44} /><Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} formatter={v => [`${fmt(v, 4)} kW`, 'Power']} /><Line type="monotone" dataKey="power" stroke="#59d9bd" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></div>
      <p className="detail-note">{detail.maintenance_note}</p><button className="button" onClick={onClose}>Close</button>
    </section>
  </div>
}

export default function ArrayPage({ liveState }) {
  const [mode, setMode] = useState('live')
  const [date, setDate] = useState('Full month')
  const [condition, setCondition] = useState('All panels')
  const [history, setHistory] = useState(null)
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState('')
  const dateOptions = useMemo(() => dateRange(history?.metadata?.period_start, history?.metadata?.period_end), [history?.metadata])

  useEffect(() => {
    if (mode !== 'history') return
    const params = new URLSearchParams({ mode, date, condition })
    get(`/array?${params}`).then(setHistory).catch(err => setError(err.message))
  }, [mode, date, condition])

  const source = mode === 'live' ? (liveState?.readings || []) : (history?.panels || [])
  const maintenanceIds = new Set(mode === 'live' ? (liveState?.maintenance_panel_ids || []) : (history?.maintenance_ids || []))
  const panels = source.filter(panel => {
    const status = statusOf(panel)
    if (condition === 'Normal panels') return status === 'normal'
    if (condition === 'Warning panels') return status === 'warning'
    if (condition === 'Fault panels') return status === 'fault'
    if (condition === 'Maintenance required') return maintenanceIds.has(panel.panel_id)
    return true
  })
  const energy = mode === 'live' ? Number(liveState?.lifetime_energy_kwh || 0) : Number(history?.energy_kwh || 0)
  const power = mode === 'live' ? Number(liveState?.total_power_kw || 0) : Number(history?.power_kw || 0)
  const chartData = mode === 'live'
    ? (liveState?.power_trace || []).map((value, i) => ({ label: `${i + 1}`, value: Number(value) }))
    : (history?.trend || []).map(row => ({ label: row.time.slice(5), value: Number(row.value) }))

  const openPanel = async panel => {
    const params = new URLSearchParams({ mode, date })
    try { setDetail(await get(`/panels/${panel.panel_id}?${params}`)); setError('') }
    catch (err) { setError(err.message) }
  }

  return <>
    <p className="page-subtitle">Overhead 10 × 10 array · 100 individually monitored modules · select a module for readings, energy and maintenance history</p>
    <section className="panel page-toolbar">
      <label>View<select value={mode} onChange={e => { setMode(e.target.value); setError('') }}><option value="live">Live mode</option><option value="history">Historical mode</option></select></label>
      {mode === 'history' && <><label>Month<input value={history?.metadata?.period_start?.slice(0, 7) || 'Loading'} readOnly aria-label="Archived month" /></label><label>Date<select value={date} onChange={e => setDate(e.target.value)}><option>Full month</option>{dateOptions.map(day => <option key={day}>{day}</option>)}</select></label></>}
      <label>Filter<select value={condition} onChange={e => setCondition(e.target.value)}>{FILTERS.map(x => <option key={x}>{x}</option>)}</select></label>
      {mode === 'history' && <span className="archive-label">SYNTHETIC ARCHIVE · READ ONLY</span>}
    </section>
    {error && <div role="alert" className="notice">{error}</div>}
    <div className="array-layout">
      <aside className="array-summary panel">
        <div className="eyebrow">{mode === 'live' ? 'ARRAY OUTPUT' : history?.title || 'HISTORICAL SNAPSHOT'}</div>
        <div className="array-output">{fmt(mode === 'live' ? power : energy)} <small>{mode === 'live' ? 'kW' : 'kWh'}</small></div>
        <div className="array-summary-line">{mode === 'live' ? `Incoming power ${fmt(power)} kW` : `Average output ${fmt(power)} kW`}</div>
        <div className="array-summary-line">Active {mode === 'live' ? `${liveState?.panels_online ?? '—'}/100` : `${panels.filter(x => Number(x.power_w) > 5).length}/100`} · Faults {mode === 'live' ? liveState?.fault_count ?? 0 : panels.filter(x => x.condition === 'FAULT').length}</div>
        <div className="array-summary-line">{mode === 'live' ? `Lifetime ${fmt(energy, 3)} kWh` : `${history?.record_count?.toLocaleString() || '—'} hourly panel records`}</div>
        <div className="panel-title trend-title">{mode === 'live' ? 'ARRAY OUTPUT TREND' : 'PLANT ENERGY TREND'}</div>
        <div className="chart-wrap array-trend"><ResponsiveContainer width="100%" height="100%"><AreaChart data={chartData}><defs><linearGradient id="arrayFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#44c9ff" stopOpacity={0.22} /><stop offset="100%" stopColor="#44c9ff" stopOpacity={0} /></linearGradient></defs><CartesianGrid stroke="#233647" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="label" hide /><YAxis stroke="#8ca1b4" tickLine={false} axisLine={false} width={38} /><Tooltip contentStyle={{ background: '#101d2c', border: '1px solid #29445d', borderRadius: 8, color: '#e2ebe4' }} formatter={v => [`${fmt(v)} ${mode === 'live' ? 'kW' : 'kWh'}`, 'Array']} /><Area type="monotone" dataKey="value" stroke="#44c9ff" strokeWidth={2} fill="url(#arrayFill)" isAnimationActive={false} /></AreaChart></ResponsiveContainer></div>
        <div className="legend-row"><span className="legend-normal">●</span> Normal <span className="legend-warning">●</span> Monitor <span className="legend-fault">●</span> Fault</div>
      </aside>
      <section className="array-board panel" aria-label={`${panels.length} solar panels shown`}>
        <div className="array-board-head"><div><strong>SOLAR ARRAY / 100 MODULES</strong><span>{mode === 'live' ? 'LIVE TELEMETRY' : 'HISTORICAL SNAPSHOT'} · P001 — P100 · CLICK A PANEL FOR DETAIL</span></div><div className="array-energy-tag">ENERGY {fmt(energy, 3)} kWh</div></div>
        <div className="panel-grid-wrap"><div className="panel-grid" role="grid" aria-label="100 panel array">
          {Array.from({ length: 100 }, (_, i) => {
            const panelId = `P${String(i + 1).padStart(3, '0')}`
            const panel = source.find(row => row.panel_id === panelId)
            const status = panel ? statusOf(panel) : 'normal'
            const visible = panels.some(row => row.panel_id === panelId)
            const value = mode === 'live' ? `${Math.round(Number(panel?.power_w || 0))} W` : `${fmt(panel?.energy_kwh, 1)} kWh`
            return <button key={panelId} type="button" className={`panel-tile ${status} ${visible ? '' : 'filtered-out'}`} onClick={() => panel && openPanel(panel)} disabled={!panel || !visible} role="gridcell" aria-label={`${panelId}, ${value}, ${status}`} title={`${panelId} · ${value} · ${status}`}><i /> <b>{panelId}</b><span>{value}</span></button>
          })}
        </div></div>
        <div className="inverter-strip"><div><small>CENTRAL INVERTER + TRANSFORMER</small><strong>{fmt(power)} kW <span>·</span> {fmt(energy, 3)} kWh</strong></div><div><small>GRID CONNECTION</small><strong>{mode === 'live' ? 'CONNECTED' : 'ARCHIVED'}</strong></div></div>
      </section>
    </div>
    <PanelDetail detail={detail} onClose={() => setDetail(null)} />
  </>
}
