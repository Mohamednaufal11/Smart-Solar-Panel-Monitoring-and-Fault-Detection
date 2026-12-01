import numpy as np
import pandas as pd
from datetime import datetime

class PlantSimulator:
    """Single shared plant state used by every live module."""
    def __init__(self,seed=18): self.rng=np.random.default_rng(seed); self.tick=0; self.running=False; self.repaired_panels=set(); self.last_power={f'P{p:03}':0.0 for p in range(1,101)}; self.readings=self.step()
    def step(self):
        self.tick+=1; h=(12+6*np.sin(self.tick/28))%24; sun=max(0,np.sin(np.pi*(h-6)/12))
        cloud=np.clip(.20+.22*np.sin(self.tick/17)+self.rng.normal(0,.035),0,.82)
        ambient=25+6*np.sin(self.tick/35); wind=max(.2,2.3+self.rng.normal(0,.55)); irr=max(0,1000*sun*(1-cloud))
        rows=[]
        for p in range(1,101):
            shade=1-(p%11)*.004
            if p in self.repaired_panels: shade=.995
            if p==18 and p not in self.repaired_panels and self.tick%160>145: shade=.58
            pi=irr*shade; temp=ambient+pi*.026-wind*.4+self.rng.normal(0,.7)
            power=max(0,pi*.204*(1-.004*(temp-25))/1000+self.rng.normal(0,.01))
            voltage=0 if pi<8 else 38+pi*.004; current=0 if voltage==0 else power*1000/voltage
            fault=power<max(.08,pi*.204/1000*.65) and pi>150
            efficiency=0 if pi<5 else min(100,power*1000/max(pi,1)*100)
            panel_id=f'P{p:03}'
            rows.append([datetime.now().isoformat(timespec='seconds'),panel_id,pi,temp,ambient,58+8*np.sin(self.tick/23),wind,cloud*100,voltage,current,power,power*1000,efficiency,int(fault),'FAULT' if fault else ('WARNING' if shade<.97 else 'NORMAL'),shade,96.3+.25*np.sin(self.tick/15),'CONNECTED',h,np.sin(2*np.pi*h/24),np.cos(2*np.pi*h/24),self.last_power[panel_id]])
            self.last_power[panel_id]=power
        return pd.DataFrame(rows,columns=['timestamp','panel_id','irradiance','panel_temp','ambient_temp','humidity','wind_speed','cloud_cover','voltage','current','power_kw','power_w','efficiency_pct','fault_status','condition','health_factor','inverter_efficiency','grid_status','hour','hour_sin','hour_cos','history_power'])
    @property
    def total_kw(self): return float(self.readings.power_w.sum()/1000)
    def reset(self): self.tick=0; self.readings=self.step()
