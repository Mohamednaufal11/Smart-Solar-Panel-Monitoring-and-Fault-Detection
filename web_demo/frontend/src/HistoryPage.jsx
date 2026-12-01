import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, Legend, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from './api.js'
import { DataTable } from './DataTable.jsx'

const fmt = (n, digits = 2) => Number(n || 0).toLocaleString(undefined, { maximumFractionDigits: digits })
const conditions = ['All Panels', 'Normal Panels', 'Warning Panels', 'Fault Panels', 'Maintenance Required']
const columns = [
  { key: 'panel_id', label: 'Panel' }, { key: 'energy_kwh', label: 'Energy (kWh)', number: true, digits: 2 },
  { key: 'average_power_w', label: 'Average power (W)', number: true, digits: 1 }, { key: 'average_temp_c', label: 'Average temp (°C)', number: true, digits: 1 },
  { key: 'efficiency_pct', label: 'Efficiency (%)', number: true, digits: 1 },
  { key: 'condition', label: 'Condition', render: value => <span className={`status-pill ${String(value).toLowerCase()}`}>{value}</span> },
  { key: 'maintenance_required', label: 'Maintenance' },
]
const chartStyle = { background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }
function MetricCard({ title, value, unit, tone = 'lime' }) { return <section className="metric-card"><div className="metric-label">{title}</div><div className={`metric-value ${tone}`}>{value}</div><div className="metric-unit">{unit}</div></section> }

export default function HistoryPage() {
  const [date, setDate] = useState('Full month')
  const [condition, setCondition] = useState('All Panels')
  const [panel, setPanel] = useState('Entire plant')
  const [query, setQuery] = useState('')
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    try {
      const params = new URLSearchParams({ date, condition, panel, search: query })
      setData(await get(`/history?${params}`)); setError('')
    } catch (err) { setError(err.message) }
  }, [date, condition, panel, query])
  useEffect(() => { refresh() }, [refresh])
  const rows = data?.rows || []
  const dates = [...new Set((data?.charts?.daily || []).map(row => row.date))]
  const metrics = data?.metrics

  return <>
    <p className="page-subtitle">Historical analysis from the existing archive · {data?.metadata?.source || 'archive loading'} · {data?.record_count?.toLocaleString() || '—'} readings in selected period</p>
    {error && <div role="alert" className="notice">{error}</div>}
    <section className="panel page-toolbar">
      <label>Period<select value={date} onChange={event => setDate(event.target.value)}><option>Full month</option>{dates.map(day => <option key={day}>{day}</option>)}</select></label>
      <label>Condition<select value={condition} onChange={event => setCondition(event.target.value)}>{conditions.map(item => <option key={item}>{item}</option>)}</select></label>
      <label>Panel detail<select value={panel} onChange={event => setPanel(event.target.value)}><option>Entire plant</option>{rows.map(row => <option key={row.panel_id}>{row.panel_id}</option>)}</select></label>
      <label>Search panel<input value={query} onChange={event => setQuery(event.target.value)} placeholder="P001" /></label>
    </section>
    <div className="metric-grid four history-metrics">
      <MetricCard title="Energy in Period" value={fmt(metrics?.energy_kwh)} unit="kWh" />
      <MetricCard title="Daily Average" value={fmt(metrics?.daily_average_kwh)} unit="kWh · archive average" />
      <MetricCard title="Fault Panels" value={metrics?.fault_panels ?? '—'} unit={`${metrics?.warning_panels ?? '—'} warning`} tone="green" />
      <MetricCard title="Maintenance Review" value={metrics?.maintenance_review ?? '—'} unit="panel records" />
    </div>
    <div className="history-chart-grid">
      <section className="panel chart-panel"><div className="panel-title">DAILY ENERGY GENERATION <span>/ kWh</span></div><div className="chart-wrap history-chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={data?.charts?.daily || []}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="date" stroke="#91a397" tickLine={false} axisLine={false} minTickGap={25} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={chartStyle} formatter={value => [`${fmt(value)} kWh`, 'Energy']} /><Line type="monotone" dataKey="energy_kwh" stroke="#e8f31b" strokeWidth={2} dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>
      <section className="panel chart-panel"><div className="panel-title">TOP PANELS BY ENERGY</div><div className="chart-wrap history-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={data?.charts?.compare || []} layout="vertical" margin={{ left: 4, right: 12 }}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" horizontal={false} /><XAxis type="number" stroke="#91a397" /><YAxis dataKey="panel_id" type="category" stroke="#91a397" width={48} /><Tooltip contentStyle={chartStyle} formatter={value => [`${fmt(value)} kWh`, 'Energy']} /><Bar dataKey="energy_kwh" fill="#43c995" radius={[0,4,4,0]} /></BarChart></ResponsiveContainer></div></section>
      <section className="panel chart-panel"><div className="panel-title">PANEL POWER HISTORY <span>/ kW</span></div><div className="chart-wrap history-chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={data?.charts?.panel || []}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="timestamp" stroke="#91a397" tickLine={false} axisLine={false} minTickGap={25} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={chartStyle} /><Line type="monotone" dataKey="power_kw" stroke="#49c6d2" dot={false} isAnimationActive={false} /></LineChart></ResponsiveContainer></div></section>
      <section className="panel chart-panel"><div className="panel-title">FAULT AND WARNING OBSERVATIONS</div><div className="chart-wrap history-chart"><ResponsiveContainer width="100%" height="100%"><LineChart data={data?.charts?.faults || []}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} /><XAxis dataKey="date" stroke="#91a397" tickLine={false} axisLine={false} minTickGap={25} /><YAxis stroke="#91a397" tickLine={false} axisLine={false} /><Tooltip contentStyle={chartStyle} /><Legend /><Line dataKey="warnings" name="Warnings" stroke="#efbd55" dot={false} /><Line dataKey="faults" name="Faults" stroke="#ed705b" dot={false} /></LineChart></ResponsiveContainer></div></section>
    </div>
    <section className="panel table-panel"><div className="panel-title table-heading">HISTORICAL PANEL SUMMARY · {rows.length} PANELS</div><DataTable rows={rows} columns={columns} label="Historical panel analysis" /></section>
  </>
}
