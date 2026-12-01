import { useState } from 'react'
import { get } from './api.js'
import { DataTable, LIVE_PANEL_COLUMNS } from './DataTable.jsx'
import { PanelDetail } from './ArrayPage.jsx'

const FILTERS = ['All panels', 'Normal', 'Warning', 'Fault']

export default function MonitoringPage({ liveState }) {
  const [condition, setCondition] = useState('All panels')
  const [detail, setDetail] = useState(null)
  const [error, setError] = useState('')
  const rows = (liveState?.readings || []).filter(row => condition === 'All panels' || row.condition === condition.toUpperCase())
  const openPanel = async row => {
    try { setDetail(await get(`/panels/${row.panel_id}?mode=live`)); setError('') }
    catch (err) { setError(err.message) }
  }
  return <>
    <p className="page-subtitle">Live readings for all 100 independent panel sensors · filter by condition and select a row for panel detail.</p>
    <section className="panel page-toolbar"><label>Condition<select value={condition} onChange={e => setCondition(e.target.value)}>{FILTERS.map(filter => <option key={filter}>{filter}</option>)}</select></label><span className="toolbar-count">{rows.length} of 100 panels · LIVE TELEMETRY</span></section>
    {error && <div role="alert" className="notice">{error}</div>}
    <section className="panel table-panel"><DataTable rows={rows} columns={LIVE_PANEL_COLUMNS} onRowClick={openPanel} label="Live panel readings" /></section>
    <PanelDetail detail={detail} onClose={() => setDetail(null)} />
  </>
}
