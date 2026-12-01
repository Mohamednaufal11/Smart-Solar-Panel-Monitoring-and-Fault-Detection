from pathlib import Path
import numpy as np
import pandas as pd

N_PANELS = 100
FEATURES = ['irradiance', 'panel_temp', 'ambient_temp', 'humidity', 'wind_speed', 'cloud_cover', 'hour', 'hour_sin', 'hour_cos', 'panel_num', 'history_power', 'irr_temp']

def generate_dataset(path: str | Path, seed: int = 42, days: int = 30) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    times = pd.date_range(end=pd.Timestamp.now().floor('h'), periods=days*24, freq='h')
    rows=[]
    panel_eff=rng.uniform(.185,.218,N_PANELS)
    panel_loss=rng.uniform(0,.055,N_PANELS)
    for ts in times:
        h=ts.hour
        sun=max(0,np.sin(np.pi*(h-6)/12))
        ambient=22+7*np.sin(2*np.pi*(h-8)/24)+rng.normal(0,1.4)
        cloud=float(np.clip(rng.beta(2,5),0,.95)) if sun else 0
        wind=float(np.clip(rng.normal(2.4,1.1),0,9)); humidity=float(np.clip(68-20*sun+rng.normal(0,7),20,98))
        irr=max(0,1000*sun*(1-cloud)+rng.normal(0,18))
        for p in range(1,N_PANELS+1):
            shade=1-panel_loss[p-1]
            fault=(rng.random()<.0015 and sun>.2)
            actual_irr=irr*shade
            temp=ambient+actual_irr*.026-wind*.45+rng.normal(0,1.5)
            power=actual_irr*panel_eff[p-1]*(1-.004*(temp-25))/1000
            if fault: power*=rng.uniform(.28,.65)
            power=max(0,power+rng.normal(0,.018))
            volt=0 if actual_irr<10 else 38+actual_irr*.004+rng.normal(0,.8)
            current=0 if volt==0 else power*1000/volt
            rows.append((ts,f'P{p:03}',round(actual_irr,2),round(temp,2),round(ambient,2),round(humidity,2),round(wind,2),round(cloud*100,2),round(volt,2),round(current,3),round(power,4),int(fault),'FAULT' if fault else ('NORMAL' if shade>.97 else 'WARNING')))
    df=pd.DataFrame(rows,columns=['timestamp','panel_id','irradiance','panel_temp','ambient_temp','humidity','wind_speed','cloud_cover','voltage','current','power_kw','fault_status','condition'])
    df['power_w']=df.power_kw*1000
    df['efficiency_pct']=np.where(df.irradiance>0,df.power_kw*1000/(df.irradiance*1.0)*100,0)
    df['hour']=pd.to_datetime(df.timestamp).dt.hour
    df['hour_sin']=np.sin(2*np.pi*df.hour/24); df['hour_cos']=np.cos(2*np.pi*df.hour/24)
    df['panel_num']=df.panel_id.str[1:].astype(int)
    df['history_power']=df.groupby('panel_id').power_kw.transform(lambda s:s.shift().fillna(0))
    df['irr_temp']=df.irradiance*(1-.004*(df.panel_temp-25))
    Path(path).parent.mkdir(parents=True,exist_ok=True); df.to_csv(path,index=False)
    return df

if __name__=='__main__':
    generate_dataset(Path(__file__).resolve().parents[1]/'data'/'solar_dataset.csv')
