import { useCallback, useEffect, useState } from 'react'
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from 'recharts'
import { get } from './api.js'

const conditions = { 0:'Clear sky',1:'Mainly clear',2:'Partly cloudy',3:'Overcast',45:'Fog',48:'Depositing rime fog',51:'Light drizzle',53:'Drizzle',55:'Heavy drizzle',61:'Light rain',63:'Rain',65:'Heavy rain',71:'Light snow',73:'Snow',75:'Heavy snow',80:'Rain showers',81:'Rain showers',82:'Heavy rain showers',95:'Thunderstorm',96:'Thunderstorm with hail',99:'Thunderstorm with hail' }
const fmt = (value, unit = '') => value == null ? '—' : `${Number(value).toLocaleString(undefined, { maximumFractionDigits: 1 })}${unit}`

export default function WeatherPage() {
  const [weather, setWeather] = useState(null)
  const [place, setPlace] = useState('Delhi demonstration site')
  const [city, setCity] = useState('')
  const [loading, setLoading] = useState(false)
  const [error, setError] = useState('')
  const refresh = useCallback(async () => {
    setLoading(true)
    try { setWeather(await get('/weather')); setError('') }
    catch (err) { setWeather(null); setError(err.message) } finally { setLoading(false) }
  }, [])
  useEffect(() => { refresh() }, [refresh])
  const search = async event => {
    event.preventDefault()
    if (!city.trim()) return
    setLoading(true)
    try {
      const result = await get(`/weather/search?name=${encodeURIComponent(city.trim())}`)
      setPlace([result.name, result.admin1, result.country].filter(Boolean).join(', '))
      setWeather(result.weather); setCity(''); setError('')
    } catch (err) { setError(err.message) } finally { setLoading(false) }
  }
  const current = weather || {}
  const hourly = (current._hourly?.time || []).slice(0, 24).map((time, index) => ({ time: time.slice(11, 16), temperature: current._hourly.temperature_2m?.[index], precipitation: current._hourly.precipitation_probability?.[index] }))
  const daily = (current._daily?.time || []).slice(0, 7).map((day, index) => ({ day: new Date(`${day}T00:00:00`).toLocaleDateString(undefined, { weekday: 'short', day: 'numeric' }), low: current._daily.temperature_2m_min?.[index], high: current._daily.temperature_2m_max?.[index], code: current._daily.weather_code?.[index], uv: current._daily.uv_index_max?.[index] }))
  return <>
    <p className="page-subtitle">Weather comes from the live Open-Meteo service. Plant sensor readings remain simulator data and are not replaced with forecast data.</p>
    <section className="panel weather-search"><form onSubmit={search}><label htmlFor="weather-city">Find a city</label><input id="weather-city" value={city} onChange={event => setCity(event.target.value)} placeholder="City name" /><button className="button primary" disabled={loading}>Search</button></form><button className="button" onClick={refresh} disabled={loading}>{loading ? 'Updating…' : 'Refresh live weather'}</button></section>
    {error && <div role="alert" className="weather-error">Live weather unavailable: {error}. No synthetic weather is shown as actual weather.</div>}
    <section className="panel weather-hero"><div className="weather-place"><span className="eyebrow">LIVE OPEN-METEO FORECAST</span><h2>{place}</h2><div>{current.time ? `${current.time} · ${current._timezone || 'local time'}` : 'Live weather unavailable'}</div></div><div className="weather-temp">{current.temperature_2m == null ? '—' : `${fmt(current.temperature_2m)}°`}<span>{conditions[current.weather_code] || (current.weather_code == null ? 'No current conditions' : 'Variable conditions')}</span></div><div className="weather-facts"><div><span>Feels like</span><b>{fmt(current.apparent_temperature, ' °C')}</b></div><div><span>Humidity</span><b>{fmt(current.relative_humidity_2m, ' %')}</b></div><div><span>Wind speed</span><b>{fmt(current.wind_speed_10m, ' km/h')}</b></div><div><span>Precipitation</span><b>{fmt(current.precipitation, ' mm')}</b></div><div><span>Sunrise</span><b>{current._daily?.sunrise?.[0]?.slice(11, 16) || '—'}</b></div><div><span>Sunset</span><b>{current._daily?.sunset?.[0]?.slice(11, 16) || '—'}</b></div></div></section>
    <div className="weather-grid"><section className="panel chart-panel"><div className="panel-title">HOURLY TEMPERATURE <span>/ NEXT 24 HOURS · °C</span></div><div className="chart-wrap weather-chart"><ResponsiveContainer width="100%" height="100%"><AreaChart data={hourly}><defs><linearGradient id="weatherFill" x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor="#ffc95b" stopOpacity={0.22}/><stop offset="100%" stopColor="#ffc95b" stopOpacity={0}/></linearGradient></defs><CartesianGrid stroke="#24352b" strokeDasharray="3 4" vertical={false}/><XAxis dataKey="time" stroke="#91a397" interval={3}/><YAxis stroke="#91a397"/><Tooltip contentStyle={{background:'#101a14',border:'1px solid #344c38',color:'#e2ebe4'}}/><Area type="monotone" dataKey="temperature" stroke="#ffc95b" fill="url(#weatherFill)" connectNulls/></AreaChart></ResponsiveContainer>{!hourly.length && <div className="chart-empty">Hourly forecast unavailable</div>}</div></section>
      <section className="panel forecast-panel"><div className="panel-title">7 DAY FORECAST <span>/ LIVE FORECAST</span></div>{daily.map(item => <div className="forecast-row" key={item.day}><b>{item.day}</b><span>{conditions[item.code] || '—'}</span><small>UV {fmt(item.uv)}</small><strong>{fmt(item.high, '°')} / {fmt(item.low, '°')}</strong></div>)}{!daily.length && <div className="table-empty">Forecast unavailable</div>}</section></div>
    <p className="weather-attribution">Live weather service: Open-Meteo · Updated {current.time || 'not available'}{current._timezone ? ` · ${current._timezone}` : ''}</p>
  </>
}
