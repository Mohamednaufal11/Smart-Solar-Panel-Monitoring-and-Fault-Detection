import { useCallback, useEffect, useMemo, useState } from 'react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get, liveSocketUrl, post } from './api.js'
import ArrayPage from './ArrayPage.jsx'
import MonitoringPage from './MonitoringPage.jsx'
import PredictionPage from './PredictionPage.jsx'
import FaultsPage from './FaultsPage.jsx'
import MaintenancePage from './MaintenancePage.jsx'
import HistoryPage from './HistoryPage.jsx'
import WeatherPage from './WeatherPage.jsx'
import FinancePage from './FinancePage.jsx'
import ReportsPage from './ReportsPage.jsx'
import ModelsPage from './ModelsPage.jsx'
import SettingsPage from './SettingsPage.jsx'

export const PAGES = [
  ['dashboard', 'Overview Dashboard'], ['array', 'Solar Plant Array'], ['monitoring', 'Live Monitoring'],
  ['prediction', 'Power Prediction'], ['faults', 'Fault Detection'], ['maintenance', 'Maintenance Management'],
  ['history', 'Historical Analysis'], ['weather', 'Weather Information'], ['finance', 'Revenue & Financial Analytics'],
  ['reports', 'Performance Reports'], ['models', 'Dataset & ML Models'], ['settings', 'Settings'],
]

function routeId() {
  const path = location.pathname.replace(/^\/+|\/+$/g, '')
  return PAGES.find(([id]) => id === path)?.[0] || 'dashboard'
}
const fmt = (n, digits = 2) => Number(n || 0).toLocaleString(undefined, { minimumFractionDigits: digits, maximumFractionDigits: digits })

export function MetricCard({ title, value, unit, tone = 'lime' }) {
  return <section className="metric-card"><div className="metric-label">{title}</div><div className={`metric-value ${tone}`}>{value}</div><div className="metric-unit">{unit}</div></section>
}

function Placeholder({ title }) {
  return <><p className="page-subtitle">Live plant data and original application behavior.</p><section className="panel empty-state"><span className="status-dot" />{title} is being added in the incremental build.</section></>
}

function Dashboard({ state }) {
  const metrics = [
    ['Current Power', state ? fmt(state.total_power_kw) : '—', 'kW now'],
    ['Energy Today', state ? fmt(state.today_energy_kwh, 4) : '—', 'kWh'],
    ['Plant Efficiency', state ? fmt(state.efficiency_pct, 1) : '—', '%'],
    ['Panels Online', `${state?.panels_online ?? '—'}`, '/ 100'],
    ['Inverter Output', state ? fmt(state.inverter_output_kw) : '—', 'kW'],
    ['Operating Status', state ? (state.running ? 'RUNNING' : 'PAUSED') : 'CONNECTING', 'simulation'],
  ]
  const chartData = (state?.power_trace || []).map((kw, index) => ({ tick: index + 1, kw }))
  return <>
    <p className="page-subtitle">Live simulated plant telemetry · all values derive from the shared plant state</p>
    <section className="total-hero">
      <div><div className="eyebrow">TOTAL GENERATED / PERSISTENT LIFETIME COUNTER</div><div className="hero-value">{state ? `${fmt(state.lifetime_energy_kwh, 4)} kWh` : '—'}</div><div className="hero-note">Starts accumulating when the live simulation is running · saved on this device</div></div>
      <span className="live-chip"><i />LIVE SIMULATION</span>
    </section>
    <div className="metric-grid six">
      {metrics.map(([title, value, unit], index) => <MetricCard key={title} title={title} value={value} unit={unit} tone={index === 5 ? 'green' : 'lime'} />)}
    </div>
    <section className="panel chart-panel">
      <div className="panel-title">LIVE POWER OUTPUT <span>/ kW</span></div>
      <div className="chart-wrap dashboard-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={chartData} margin={{ top: 12, right: 14, left: 0, bottom: 0 }}>
        <defs><linearGradient id="powerFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#e8f31b" stopOpacity={0.24} /><stop offset="100%" stopColor="#e8f31b" stopOpacity={0} /></linearGradient></defs>
        <CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false} />
        <XAxis dataKey="tick" hide />
        <YAxis stroke="#7f9385" tickLine={false} axisLine={false} width={42} />
        <Tooltip contentStyle={{ background: '#101a14', border: '1px solid #344c38', borderRadius: 8, color: '#e2ebe4' }} formatter={(v) => [`${fmt(v)} kW`, 'Plant output']} labelFormatter={() => 'Live tick'} />
        <Area type="monotone" dataKey="kw" stroke="#e8f31b" strokeWidth={2.8} fill="url(#powerFill)" isAnimationActive={false} />
      </AreaChart></ResponsiveContainer></div>
      <div className="chart-footnote">Operating status · Grid connected · Shared simulator clock · Fault count and maintenance queue update live</div>
    </section>
  </>
}

export default function App() {
  const [page, setPage] = useState(routeId)
  const [state, setState] = useState(null)
  const [weatherBadge, setWeatherBadge] = useState('WEATHER  ·  retrieving')
  const [notice, setNotice] = useState('')
  const title = useMemo(() => PAGES.find(([id]) => id === page)?.[1] || PAGES[0][1], [page])

  const refresh = useCallback(async () => {
    try { setState(await get('/state')); setNotice('') }
    catch (error) { setNotice(`Backend connection failed: ${error.message}`) }
  }, [])

  useEffect(() => {
    const onPop = () => setPage(routeId())
    addEventListener('popstate', onPop)
    refresh()
    const socket = new WebSocket(liveSocketUrl())
    socket.onmessage = (event) => { try { setState(JSON.parse(event.data)) } catch { /* malformed messages are ignored */ } }
    socket.onopen = () => { socket.send('ready') }
    socket.onerror = () => { /* REST snapshot remains available */ }
    const refreshTimer = setInterval(refresh, 8000)
    get('/weather').then(data => setWeatherBadge(`${data.temperature_2m}°C  ·  ${data.weather_code === 0 ? 'Clear sky' : 'Live weather'}`)).catch(() => setWeatherBadge('WEATHER  ·  unavailable'))
    return () => { removeEventListener('popstate', onPop); clearInterval(refreshTimer); socket.close() }
  }, [refresh])

  const navigate = (id) => {
    const path = id === 'dashboard' ? '/' : `/${id}`
    history.pushState({}, '', path)
    setPage(id)
  }
  const control = async (action, speed) => {
    try { setState(await post('/simulation', { action, ...(speed ? { speed } : {}) })); setNotice('') }
    catch (error) { setNotice(error.message) }
  }
  const setSpeed = (speed) => control(state?.running ? 'start' : 'pause', speed)

  return <div className="app-shell">
    <aside className="sidebar">
      <div className="brand"><span className="brand-sun">☀</span><span className="brand-name">SOLAR TWIN</span></div>
      <div className="side-caption">PLANT CONTROL CENTER</div>
      <nav aria-label="Main navigation" className="nav-list">
        {PAGES.map(([id, label]) => <button type="button" key={id} title={label} className={`nav-button ${page === id ? 'active' : ''}`} onClick={() => navigate(id)} aria-current={page === id ? 'page' : undefined}><span className="nav-marker" />{label}</button>)}
      </nav>
      <div className={`simulation-state ${state?.running ? 'is-running' : ''}`}><i />SIMULATION {state?.running ? 'RUNNING' : 'PAUSED'}</div>
    </aside>
    <main className="main-area">
      <header className="app-header">
        <div className="header-title"><h1>{title}</h1><div className="header-status">SIMULATED PLANT TELEMETRY <b>·</b> {state ? `${state.panels_online} / ${state.readings?.length ?? '—'} PANELS ONLINE` : 'CONNECTING TO SIMULATOR'}</div></div>
        <div className="weather-badge" aria-live="polite">{weatherBadge}</div>
      </header>
      <div className="global-controls">
        <div className="control-spacer" />
        <button className="button primary" onClick={() => control('start')}>Start</button>
        <button className="button" onClick={() => control('pause')}>Pause</button>
        <button className="button" onClick={() => control('reset')}>Reset</button>
        <label className="speed-control"><span className="sr-only">Simulation speed</span><select value={state?.speed || '1×'} onChange={e => setSpeed(e.target.value)} aria-label="Simulation speed">{['0.5×', '1×', '2×', '5×'].map(x => <option key={x}>{x}</option>)}</select></label>
      </div>
      {notice && <div role="alert" className="notice">{notice}</div>}
      <div className="page-scroll"><div className="page-content">{page === 'dashboard' ? <Dashboard state={state} /> : page === 'array' ? <ArrayPage liveState={state} /> : page === 'monitoring' ? <MonitoringPage liveState={state} /> : page === 'prediction' ? <PredictionPage running={state?.running} /> : page === 'faults' ? <FaultsPage running={state?.running} /> : page === 'maintenance' ? <MaintenancePage running={state?.running} /> : page === 'history' ? <HistoryPage /> : page === 'weather' ? <WeatherPage /> : page === 'finance' ? <FinancePage /> : page === 'reports' ? <ReportsPage /> : page === 'models' ? <ModelsPage /> : page === 'settings' ? <SettingsPage /> : <Placeholder title={title} />}</div></div>
    </main>
  </div>
}
