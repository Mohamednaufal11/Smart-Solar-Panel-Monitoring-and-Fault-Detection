import { useCallback, useEffect, useState } from 'react'
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { download, get } from './api.js'

const kinds = ['Daily generation', 'Panel performance', 'Fault observations', 'Maintenance assessment', 'Financial summary', 'ML evaluation']
const fmt = n => n == null ? '—' : Number(n).toLocaleString(undefined, { maximumFractionDigits: 2 })

export default function ReportsPage() {
  const [summary, setSummary] = useState(null)
  const [kind, setKind] = useState(kinds[0])
  const [error, setError] = useState('')
  const refresh = useCallback(async () => { try { setSummary(await get('/reports/summary')); setError('') } catch (err) { setError(err.message) } }, [])
  useEffect(() => { refresh() }, [refresh])
  const exportFile = async format => {
    try { await download(`/reports?kind=${encodeURIComponent(kind)}&format=${format}`, `${kind.toLowerCase().replaceAll(' ', '_')}.${format}`) }
    catch (err) { setError(err.message) }
  }
  return <>
    <p className="page-subtitle">Reports are generated from the existing dataset, current model evaluation, and live service calculations.</p>
    {error && <div className="notice" role="alert">{error}</div>}
    <div className="metric-grid four"><section className="metric-card"><div className="metric-label">Dataset Coverage</div><div className="metric-value lime">{summary?.dataset_rows?.toLocaleString() ?? '—'}</div><div className="metric-unit">rows · {summary?.panel_count ?? '—'} panels</div></section><section className="metric-card"><div className="metric-label">Daily Archive</div><div className="metric-value lime">{summary?.daily?.length ?? '—'}</div><div className="metric-unit">days with stored data</div></section><section className="metric-card"><div className="metric-label">Mean Panel Output</div><div className="metric-value lime">{fmt(summary?.mean_power_kw)}</div><div className="metric-unit">kW per panel · dataset mean</div></section><section className="metric-card"><div className="metric-label">Fault Observations</div><div className="metric-value green">{summary?.fault_observations?.toLocaleString() ?? '—'}</div><div className="metric-unit">dataset rows labeled as fault</div></section></div>
    <section className="panel chart-panel reports-chart-panel"><div className="panel-title">DAILY GENERATION FROM DATASET <span>/ kWh</span></div><div className="chart-wrap reports-chart"><ResponsiveContainer width="100%" height="100%"><BarChart data={summary?.daily || []}><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false}/><XAxis dataKey="date" stroke="#91a397" minTickGap={24}/><YAxis stroke="#91a397"/><Tooltip contentStyle={{background:'#101a14',border:'1px solid #344c38',color:'#e2ebe4'}} formatter={v => [`${fmt(v)} kWh`, 'Generation']}/><Bar dataKey="energy_kwh" name="Energy" fill="#43c995" radius={[3,3,0,0]}/></BarChart></ResponsiveContainer></div></section>
    <section className="panel report-export"><div><div className="panel-title">EXPORT DATA REPORT</div><p>Choose one of the report datasets from the existing application and download it as CSV or PDF.</p><label>Report type<select value={kind} onChange={event => setKind(event.target.value)}>{kinds.map(item => <option key={item}>{item}</option>)}</select></label></div><div className="report-actions"><button className="button primary" onClick={() => exportFile('csv')}>Download CSV</button><button className="button" onClick={() => exportFile('pdf')}>Download PDF</button></div></section>
    <section className="panel report-top"><div className="panel-title">TOP PANELS BY AVERAGE OUTPUT</div><div className="report-top-list">{(summary?.top || []).map(row => <div key={row.panel_id}><b>{row.panel_id}</b><span>{fmt(row.average_power_kw)} kW average</span></div>)}</div></section>
  </>
}
