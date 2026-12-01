import { useCallback, useEffect, useState } from 'react'
import { DataTable } from './DataTable.jsx'
import { get } from './api.js'

const columns = [
  { key: 'panel_id', label: 'Panel' },
  { key: 'fault_type', label: 'Detected condition' },
  { key: 'severity', label: 'Severity', render: value => <span className={`status-pill ${String(value).toLowerCase() === 'high' ? 'fault' : 'warning'}`}>{value}</span> },
  { key: 'power_w', label: 'Power (W)', number: true, digits: 1 },
  { key: 'expected_w', label: 'Expected (W)', number: true, digits: 1 },
  { key: 'reason', label: 'Evidence' },
]

export default function FaultsPage({ running }) {
  const [data, setData] = useState(null)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    try { setData(await get('/faults')); setError('') } catch (err) { setError(err.message) }
  }, [])
  useEffect(() => {
    refresh()
    const timer = setInterval(refresh, running ? 1500 : 6000)
    return () => clearInterval(timer)
  }, [refresh, running])

  return <>
    <p className="page-subtitle">Live detection using the simulator readings, original engineering rules and the saved Isolation Forest when available.</p>
    {error && <div className="notice" role="alert">{error}</div>}
    <section className="fault-summary-grid">
      <article className="panel fault-summary"><span>Panels assessed</span><strong>{data?.panel_count ?? '—'}</strong><small>Current shared plant state</small></article>
      <article className="panel fault-summary"><span>Require attention</span><strong className={data?.attention_count ? 'danger-number' : ''}>{data?.attention_count ?? '—'}</strong><small>Rule and model assessment</small></article>
      <article className="panel fault-summary"><span>ML anomalies</span><strong>{data?.anomaly_count ?? '—'}</strong><small>Isolation Forest flags</small></article>
    </section>
    <section className="panel fault-engine"><div className="panel-title">ACTIVE DETECTION PIPELINE</div><p>{data?.detector || 'Loading detector status…'}</p><small>Fault labels are computed from live readings and model outputs. No fixed or demonstration fault results are inserted.</small></section>
    <section className="panel table-panel"><div className="panel-title table-heading">PANELS REQUIRING ATTENTION · {data?.rows?.length ?? 0}</div><DataTable rows={data?.rows || []} columns={columns} label="Detected panel faults" /></section>
  </>
}
