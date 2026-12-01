import { useEffect, useState } from 'react'
import { get, put } from './api.js'

export default function SettingsPage() {
  const [form, setForm] = useState({ site_label: 'Delhi demonstration site', latitude: 28.6139, longitude: 77.209 })
  const [message, setMessage] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  useEffect(() => { get('/settings').then(setForm).catch(err => setError(err.message)) }, [])
  const update = event => setForm(previous => ({ ...previous, [event.target.name]: event.target.type === 'number' ? Number(event.target.value) : event.target.value }))
  const save = async event => {
    event.preventDefault(); setSaving(true); setMessage(''); setError('')
    try { setForm(await put('/settings', form)); setMessage('Location settings saved for this web session. Use Weather Information to refresh live conditions.') }
    catch (err) { setError(err.message) } finally { setSaving(false) }
  }
  return <>
    <p className="page-subtitle">Plant identity and weather coordinates for this web application session.</p>
    {message && <div className="success-notice" role="status">{message}</div>}{error && <div className="notice" role="alert">{error}</div>}
    <form className="panel settings-form" onSubmit={save}><div className="panel-title">PLANT AND WEATHER SETTINGS</div><label>Site label<input name="site_label" maxLength="120" value={form.site_label} onChange={update} required /></label><div className="settings-coordinate-grid"><label>Latitude<input type="number" name="latitude" min="-90" max="90" step="0.0001" value={form.latitude} onChange={update} required /></label><label>Longitude<input type="number" name="longitude" min="-180" max="180" step="0.0001" value={form.longitude} onChange={update} required /></label></div><p>Coordinates are sent to the existing Open-Meteo weather service. Solar readings and energy calculations continue to come from the simulator.</p><button type="submit" className="button primary" disabled={saving}>{saving ? 'Saving…' : 'Save location and refresh weather'}</button></form>
  </>
}
