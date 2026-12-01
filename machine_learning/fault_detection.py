import numpy as np

def assess(readings, predictions=None, anomaly_flags=None):
    out=[]
    for i,(_,r) in enumerate(readings.iterrows()):
        expected=float(predictions[i]) if predictions is not None else float(r.power_kw/max(.45,float(r.get('health_factor',1))))
        actual=float(r.power_kw); deviation=max(0,(expected-actual)/max(expected,.01))
        category=None; action=''
        if int(r.fault_status): category='Unexpected power reduction'; action='Inspect shading, surface cleanliness and electrical connections.'
        elif float(r.panel_temp)>68: category='Panel overheating'; action='Check ventilation and inspect panel temperature.'
        elif deviation>.20: category='Panel underperformance'; action='Clean panel and inspect shading and DC connections.'
        elif deviation>.09: category='Performance warning'; action='Monitor output and compare with neighboring panels.'
        elif anomaly_flags is not None and bool(anomaly_flags[i]): category='Isolation Forest anomaly'; action='Check sensor integrity, shading, surface cleanliness and DC connector condition.'
        if category: out.append({'panel_id':r.panel_id,'category':category,'severity':'HIGH' if deviation>.3 or float(r.panel_temp)>75 else 'MEDIUM' if deviation>.15 else 'LOW','actual_kw':actual,'expected_kw':expected,'deviation':deviation,'deviation_pct':deviation*100,'recommendation':action,'timestamp':r.timestamp})
    return out
