import requests

def current_weather(latitude=28.6139,longitude=77.2090):
    url='https://api.open-meteo.com/v1/forecast'
    params={'latitude':latitude,'longitude':longitude,'current':'temperature_2m,relative_humidity_2m,apparent_temperature,precipitation,weather_code,wind_speed_10m,is_day','hourly':'temperature_2m,precipitation_probability,weather_code,wind_speed_10m','daily':'weather_code,temperature_2m_max,temperature_2m_min,sunrise,sunset,uv_index_max,precipitation_sum','forecast_days':7,'timezone':'auto'}
    r=requests.get(url,params=params,timeout=10); r.raise_for_status(); data=r.json(); current=data['current']; current['_hourly']=data.get('hourly',{}); current['_daily']=data.get('daily',{}); current['_timezone']=data.get('timezone','local')
    return current

def geocode_city(name):
    r=requests.get('https://geocoding-api.open-meteo.com/v1/search',params={'name':name,'count':1,'language':'en','format':'json'},timeout=8); r.raise_for_status()
    results=r.json().get('results') or []
    if not results: raise ValueError(f'No matching location found for {name}.')
    place=results[0]; return {'name':place['name'],'admin1':place.get('admin1',''),'country':place.get('country',''),'latitude':place['latitude'],'longitude':place['longitude']}

def condition(code):
    if code==0:return 'Clear sky'
    if code in (1,2,3):return 'Partly cloudy'
    if code in (45,48):return 'Fog'
    if code in (51,53,55,56,57):return 'Drizzle'
    if code in (61,63,65,66,67,80,81,82):return 'Rain'
    if code in (71,73,75,77,85,86):return 'Snow'
    if code in (95,96,99):return 'Thunderstorm'
    return 'Variable conditions'
