import { useCallback, useEffect, useState } from 'react'
import { DataTable } from './DataTable.jsx'
import { get, post } from './api.js'

const conditions = ['All panels', 'Normal panels', 'Warning panels', 'Faulty panels', 'Maintenance required']
const liveColumns = [
  { key: 'panel_id', label: 'Panel' }, { key: 'power_w', label: 'Output (W)', number: true, digits: 1 },
  { key: 'predicted_kw', label: 'Expected (kW)', number: true, digits: 3 }, { key: 'performance_pct', label: 'Performance (%)', number: true, digits: 1 },
  { key: 'panel_temp', label: 'Temperature (°C)', number: true, digits: 1 },
  { key: 'maintenance_status', label: 'Assessment', render: value => <span className={`status-pill ${String(value).toLowerCase() === 'fault' ? 'fault' : String(value).toLowerCase() === 'warning' ? 'warning' : 'normal'}`}>{value}</span> },
  { key: 'work_order', label: 'Work order' }, { key: 'recommendation', label: 'Recommendation' },
]
const historyColumns = [
  { key: 'panel_id', label: 'Panel' }, { key: 'condition', label: 'Condition' },
  { key: 'energy_kwh', label: 'Energy (kWh)', number: true, digits: 2 }, { key: 'average_power_w', label: 'Average (W)', number: true, digits: 1 },
  { key: 'reason', label: 'Assessment reason' }, { key: 'maintenance_action', label: 'Recorded action' }, { key: 'date_detected', label: 'Date' },
]

export default function MaintenancePage({ running }) {
  const [tab, setTab] = useState('live')
  const [condition, setCondition] = useState('All panels')
  const [query, setQuery] = useState('')
  const [rows, setRows] = useState([])
  const [error, setError] = useState('')
  const [busyPanel, setBusyPanel] = useState('')
  const refresh = useCallback(async () => {
    try {
      const params = new URLSearchParams({ tab, condition, search: query })
      setRows((await get(`/maintenance?${params}`)).rows); setError('')
    } catch (err) { setError(err.message) }
  }, [tab, condition, query])
  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, running && tab === 'live' ? 2500 : 12000)
    return () => clearInterval(timer)
  }, [refresh, running, tab])
  const complete = async panel => {
    try { setBusyPanel(panel); await post(`/maintenance/${panel}/complete`, {}); await refresh() }
    catch (err) { setError(err.message) } finally { setBusyPanel('') }
  }
  const visibleColumns = tab === 'live' ? [...liveColumns, { key: 'action', label: 'Action', render: (_, row) => row.work_order === 'OPEN' ? <button className="button compact" disabled={busyPanel === row.panel_id} onClick={event => { event.stopPropagation(); complete(row.panel_id) }}>Complete</button> : '—' }] : historyColumns

  return <>
    <p className="page-subtitle">Maintenance assessments use live model output and recorded historical maintenance from the web database copy.</p>
    <section className="panel page-toolbar maintenance-toolbar">
      <div className="segmented-control" role="tablist" aria-label="Maintenance data"><button className={tab === 'live' ? 'selected' : ''} role="tab" aria-selected={tab === 'live'} onClick={() => setTab('live')}>Live assessment</button><button className={tab === 'history' ? 'selected' : ''} role="tab" aria-selected={tab === 'history'} onClick={() => setTab('history')}>History</button></div>
      <label>Assessment<select value={condition} onChange={event => setCondition(event.target.value)}>{conditions.map(value => <option key={value}>{value}</option>)}</select></label>
      <label>Panel search<input value={query} onChange={event => setQuery(event.target.value)} placeholder="P001" /></label>
      <span className="toolbar-count">{rows.length} RECORDS</span>
    </section>
    {error && <div role="alert" className="notice">{error}</div>}
    <section className="panel table-panel"><div className="panel-title table-heading">{tab === 'live' ? 'CURRENT MAINTENANCE ASSESSMENT' : 'HISTORICAL MAINTENANCE RECORDS'}</div><DataTable rows={rows} columns={visibleColumns} label={`${tab} maintenance assessments`} /></section>
  </>
}
