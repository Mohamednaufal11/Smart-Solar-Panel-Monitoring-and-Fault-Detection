from pathlib import Path
import sys, json, traceback
import numpy as np
import pandas as pd
import pyqtgraph as pg
from PySide6.QtCore import Qt, QTimer, Signal, QObject, QRunnable, QThreadPool
from PySide6.QtGui import QColor, QPainter, QPen, QBrush, QFont, QPolygonF, QLinearGradient
from PySide6.QtCore import QPointF
from PySide6.QtWidgets import (QApplication,QMainWindow,QWidget,QDialog,QHBoxLayout,QVBoxLayout,QLabel,QPushButton,QStackedWidget,QFrame,QGridLayout,QTableWidget,QTableWidgetItem,QHeaderView,QComboBox,QSpinBox,QDoubleSpinBox,QFormLayout,QLineEdit,QMessageBox,QFileDialog,QProgressBar,QSplitter,QTabWidget,QScrollArea)
from machine_learning.dataset_generator import generate_dataset, FEATURES
from machine_learning.historical_archive import load_or_create_previous_month, summarize_panels, historical_financial_summary
from machine_learning.train_prediction import train_models, evaluate_models
from machine_learning.fault_detection import assess
from simulation.plant_simulator import PlantSimulator
from database.database import PlantDB
from weather.weather_service import current_weather, condition, geocode_city

ROOT=Path(__file__).resolve().parent
DATA=ROOT/'data'; MODELS=ROOT/'models'; OUTPUT=ROOT/'outputs'; REPORTS=OUTPUT/'reports'
for p in (DATA,MODELS,REPORTS): p.mkdir(parents=True,exist_ok=True)
pg.setConfigOptions(background='#0b110f',foreground='#d9e5dc',antialias=True)

STYLE='''
* { font-family: Segoe UI; color:#e2ebe4; }
QMainWindow,QWidget { background:#0b110f; }
QFrame#sidebar { background:#080d0b; border-right:1px solid #1e2b24; }
QFrame#card { background:#111a15; border:1px solid #26372d; border-radius:15px; }
QFrame#card:hover { background:#15221a; border:1px solid #52743b; }
QFrame#totalHero { background:qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #10251a,stop:0.62 #07100c,stop:1 #203512); border:1px solid #445b2b; border-radius:18px; }
QFrame#totalHero QLabel { color:#ffffff; }
QLabel#muted { color:#91a397; }
QLabel#title { font-size:25px; font-weight:700; color:#f1f6f1; }
QLabel#metric { font-size:22px; font-weight:700; color:#ecf51c; }
QPushButton { background:#121c16; border:1px solid #2b3b31; border-radius:9px; padding:9px 12px; text-align:left; }
QPushButton:hover { background:#1b2a20; border-color:#81903e; }
QPushButton#nav { border:0; background:transparent; padding:11px 13px; color:#a5b2a8; }
QPushButton#nav:hover,QPushButton#active { background:#17251b; color:#e8f31b; border-left:3px solid #e8f31b; }
QPushButton#primary { background:#e4ee16; border:0; color:#10150e; font-weight:750; text-align:center; }
QTableWidget { background:#0e1712; alternate-background-color:#142019; gridline-color:#26372d; border:1px solid #26372d; selection-background-color:#304326; }
QHeaderView::section { background:#17231b; color:#c2cec4; padding:8px; border:0; }
QComboBox,QSpinBox,QDoubleSpinBox,QLineEdit { background:#111b15; color:#e2ebe4; border:1px solid #304337; border-radius:7px; padding:7px; }
QToolTip { background:#111b15; color:#f3f8ff; border:1px solid #81903e; padding:7px; }
'''

class WorkerSignals(QObject): done=Signal(object); error=Signal(str)
class Worker(QRunnable):
    def __init__(self,fn): super().__init__(); self.fn=fn; self.signals=WorkerSignals()
    def run(self):
        try:self.signals.done.emit(self.fn())
        except Exception as e:self.signals.error.emit(str(e))

class PlantMap(QWidget):
    selected=Signal(str)
    def __init__(self,parent=None):
        super().__init__(parent); self.df=pd.DataFrame(); self.setMinimumHeight(420); self.hover=''; self.phase=0; self.live_mode=True; self.maintenance_ids=set(); self.panel_filter='All panels'; self.setMouseTracking(True)
        self.animation=QTimer(self); self.animation.setInterval(50); self.animation.timeout.connect(self._animate); self.animation.start()
    def _animate(self):
        if self.live_mode:
            self.phase=(self.phase+.012)%1; self.update()
    def set_data(self,df,live_mode=True,maintenance_ids=None,panel_filter='All panels'):
        self.df=df; self.live_mode=live_mode; self.maintenance_ids=set(maintenance_ids or ()); self.panel_filter=panel_filter; self.update()
    def _status(self,pid,row):
        if bool(row.get('fault_status',0)) or row.get('condition')=='FAULT': return 'fault'
        if row.get('condition')=='WARNING' or float(row.get('health_factor',1))<.97: return 'warning'
        return 'normal'
    def _visible(self,pid,row):
        status=self._status(pid,row)
        return self.panel_filter=='All panels' or (self.panel_filter=='Normal panels' and status=='normal') or (self.panel_filter=='Warning panels' and status=='warning') or (self.panel_filter=='Fault panels' and status=='fault') or (self.panel_filter=='Maintenance required' and pid in self.maintenance_ids)
    def _rects(self):
        # Straight overhead layout: exactly ten rows of ten equal-sized modules.
        w=self.width(); pitch_x=min(104,(w-56)/10); pitch_y=min(48,max(16,(self.height()-200)/11))
        panel_w=pitch_x-8; panel_h=max(12,pitch_y-5); x0=(w-(10*pitch_x-8))/2; y0=73; rects={}
        for row in range(10):
            for col in range(10):
                rects[f'P{row*10+col+1:03}']=(x0+col*pitch_x,y0+row*pitch_y,panel_w,panel_h,row,col)
        return rects
    def paintEvent(self,event):
        p=QPainter(self); p.setRenderHint(QPainter.RenderHint.Antialiasing); width=self.width(); height=self.height(); p.fillRect(self.rect(),QColor('#08111e'))
        # Subtle navy vignette and technical grid keep the focus on the live modules.
        bg=QLinearGradient(0,0,width,height); bg.setColorAt(0,QColor('#0b1a2a')); bg.setColorAt(1,QColor('#07101b')); p.fillRect(self.rect(),bg)
        p.setPen(QPen(QColor(95,142,180,18),1))
        for x in range(0,width,32): p.drawLine(x,58,x,height-105)
        for y in range(64,height-100,32): p.drawLine(0,y,width,y)
        rects=self._rects(); byid=self.df.set_index('panel_id').to_dict('index') if len(self.df) else {}
        mode='LIVE TELEMETRY' if self.live_mode else 'HISTORICAL SNAPSHOT'
        p.setPen(QColor('#eff6ff')); p.setFont(QFont('Segoe UI',10,QFont.Weight.Bold)); p.drawText(18,27,'SOLAR ARRAY  /  100 MODULES'); p.setPen(QColor('#8ea8c2')); p.setFont(QFont('Segoe UI',8,QFont.Weight.DemiBold)); p.drawText(18,46,f'{mode}  •  P001 — P100  •  CLICK A PANEL FOR DETAIL')
        p.setPen(QColor('#66c9ff')); p.setFont(QFont('Segoe UI',8,QFont.Weight.Bold)); p.drawText(max(20,width-220),28,f"ENERGY  {getattr(self,'total_generated',0):,.3f} kWh")
        # One row cable and one power-scaled pulse per row; no animation for zero output or history.
        row_power=[]
        for row in range(10): row_power.append(sum(float(byid.get(f'P{row*10+c+1:03}',{}).get('power_w',0)) for c in range(10)))
        bus_y=height-150; center=width/2
        p.setPen(QPen(QColor('#24455c'),2)); p.drawLine(QPointF(center,bus_y),QPointF(center,bus_y+8))
        for row,total in enumerate(row_power):
            rx,ry,rw,rh,_,_=rects[f'P{row*10+10:03}']; trunk_x=width-10; join_y=ry+rh/2; branch_x=rx+rw
            p.setPen(QPen(QColor('#18384a'),1)); p.drawLine(QPointF(branch_x,join_y),QPointF(trunk_x,join_y)); p.drawLine(QPointF(trunk_x,join_y),QPointF(trunk_x,bus_y)); p.drawLine(QPointF(trunk_x,bus_y),QPointF(center,bus_y))
            if self.live_mode and total>0.5:
                progress=(self.phase*(.35+min(total/1500,1)*.65)+row*.093)%1
                alpha=int(90+150*min(total/1500,1)); branch_len=max(1,trunk_x-branch_x); vertical_len=max(1,bus_y-join_y)
                if progress<branch_len/(branch_len+vertical_len): point=QPointF(branch_x+branch_len*progress*(branch_len+vertical_len)/branch_len,join_y)
                else: point=QPointF(trunk_x,join_y+vertical_len*(progress-branch_len/(branch_len+vertical_len))*(branch_len+vertical_len)/vertical_len)
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(71,211,255,alpha)); p.drawEllipse(point,3.3,3.3)
        # Individual premium glass tiles, rendered overhead with a consistent 2D footprint.
        for pid,(x,y,pw,ph,row,col) in rects.items():
            r=byid.get(pid,{})
            if not self._visible(pid,r): continue
            status=self._status(pid,r)
            accent=QColor('#ff6374') if status=='fault' else QColor('#f5bb58') if status=='warning' else QColor('#50d69a')
            if pid==self.hover: accent=QColor('#f2fbff')
            shadow=QColor(0,0,0,105); p.setPen(Qt.PenStyle.NoPen); p.setBrush(shadow); p.drawRoundedRect(int(x+2),int(y+4),int(pw),int(ph),6,6)
            glass=QLinearGradient(x,y,x,y+ph); glass.setColorAt(0,QColor('#174368')); glass.setColorAt(.48,QColor('#102d49')); glass.setColorAt(1,QColor('#0b2035'))
            p.setBrush(glass); p.setPen(QPen(QColor('#274b68'),1)); p.drawRoundedRect(int(x),int(y),int(pw),int(ph),6,6)
            # Fine photovoltaic cell divisions and a soft moving reflection band.
            p.setPen(QPen(QColor(76,145,184,105),1))
            for k in range(1,5): p.drawLine(QPointF(x+pw*k/5,y+5),QPointF(x+pw*k/5,y+ph-5))
            p.drawLine(QPointF(x+5,y+ph*.5),QPointF(x+pw-5,y+ph*.5))
            if self.live_mode:
                hx=x+((self.phase*2.2+row*.14+col*.035)%1)*(pw+22)-11
                shine=QLinearGradient(hx-7,y,hx+8,y); shine.setColorAt(0,QColor(122,220,255,0)); shine.setColorAt(.5,QColor(122,220,255,38)); shine.setColorAt(1,QColor(122,220,255,0))
                p.setPen(Qt.PenStyle.NoPen); p.setBrush(shine); p.save(); p.setClipRect(int(x+2),int(y+2),int(pw-4),int(ph-4)); p.drawRoundedRect(int(hx-8),int(y+2),17,int(ph-4),5,5); p.restore()
            p.setBrush(accent); p.setPen(Qt.PenStyle.NoPen); p.drawEllipse(QPointF(x+9,y+9),2.6,2.6)
            label_size=max(5,min(7,int(ph*.22))); p.setPen(QColor('#e8f3fc')); p.setFont(QFont('Segoe UI',label_size,QFont.Weight.Bold)); p.drawText(QPointF(x+14,y+ph*.43),pid)
            p.setPen(QColor('#9fc0d6')); p.setFont(QFont('Segoe UI',label_size)); reading=f"{float(r.get('power_w',0)):.0f} W" if self.live_mode else f"{float(r.get('energy_kwh',0)):.1f}kWh"; p.drawText(QPointF(x+14,y+ph*.82),reading)
            if self.live_mode and float(r.get('power_w',0))>0.5:
                # The tiny energy pulse is driven by this panel's own measured watts.
                speed=.15+min(float(r.get('power_w',0))/220,1)*.5; pulse=(self.phase*(speed/.65)+row*.17+col*.037)%1
                if pulse<.13:
                    p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor(86,222,255,int(150*(1-pulse/.13)))); p.drawEllipse(QPointF(x+pw*(.18+col*.01),y+ph-3),2.2,2.2)
            p.setPen(QPen(accent,1.2 if pid==self.hover else .8)); p.setBrush(Qt.BrushStyle.NoBrush); p.drawRoundedRect(int(x),int(y),int(pw),int(ph),6,6)
        # Connected central inverter block beneath the array.
        watts=sum(float(r.get('power_w',0)) for r in byid.values()); active=sum(float(r.get('power_w',0))>5 for r in byid.values()); faults=sum(bool(r.get('fault_status',0)) for r in byid.values()); volts=np.mean([float(r.get('voltage',0)) for r in byid.values()]) if byid else 0; amps=sum(float(r.get('current',0)) for r in byid.values()); nominal=sum(float(r.get('irradiance',0))*.204 for r in byid.values()); efficiency=100*watts/max(nominal,1)
        bw=min(650,width*.82); bh=57; bx=(width-bw)/2; by=height-135
        p.setPen(QPen(QColor('#2e5974'),1)); p.setBrush(QColor('#102236')); p.drawRoundedRect(int(bx),int(by),int(bw),bh,10,10)
        p.setPen(QColor('#d9efff')); p.setFont(QFont('Segoe UI',8,QFont.Weight.Bold)); p.drawText(int(bx+13),int(by+19),'CENTRAL INVERTER + TRANSFORMER')
        p.setPen(QColor('#58d5ff')); p.setFont(QFont('Segoe UI',8,QFont.Weight.Bold)); p.drawText(int(bx+13),int(by+40),f"{watts/1000:.2f} kW  •  {getattr(self,'total_generated',0):.3f} kWh")
        p.setPen(QColor('#9bb5c7')); p.setFont(QFont('Segoe UI',7)); p.drawText(int(bx+bw*.53),int(by+20),f"{active}/100 ONLINE  •  {faults} FAULTS  •  {efficiency:.1f}% EFF.")
        p.drawText(int(bx+bw*.53),int(by+40),f"DC BUS {volts*10:.0f} V  •  {amps/10:.1f} A  •  GRID CONNECTED")
    def mouseMoveEvent(self,e):
        for pid,(x,y,w,h,row,col) in self._rects().items():
            if self._visible(pid,self.df[self.df.panel_id==pid].iloc[0].to_dict()) and x<=e.position().x()<=x+w and y<=e.position().y()<=y+h:
                self.hover=pid; r=self.df[self.df.panel_id==pid]
                if len(r):
                    a=r.iloc[0]; self.setToolTip(f"{pid} | {a.power_kw:.2f} kW | {a.irradiance:.0f} W/m² | {a.panel_temp:.1f} °C | {a.condition}")
                self.setCursor(Qt.CursorShape.PointingHandCursor)
                self.update()
                return
        if self.hover: self.hover=''; self.update()
        self.setCursor(Qt.CursorShape.ArrowCursor)
    def mousePressEvent(self,e):
        for pid,(x,y,w,h,row,col) in self._rects().items():
            if self._visible(pid,self.df[self.df.panel_id==pid].iloc[0].to_dict()) and x<=e.position().x()<=x+w and y<=e.position().y()<=y+h:self.selected.emit(pid); return

def card(title,value,sub=''):
    f=QFrame(); f.setObjectName('card'); f.setMinimumHeight(118); v=QVBoxLayout(f); v.setContentsMargins(15,13,15,13); v.setSpacing(5); a=QLabel(title); a.setObjectName('muted'); a.setWordWrap(True); b=QLabel(value); b.setObjectName('metric'); b.setWordWrap(True); b.setMinimumHeight(31); c=QLabel(sub); c.setObjectName('muted'); c.setWordWrap(True); v.addWidget(a); v.addWidget(b); v.addWidget(c); return f

class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle('Solar Power Plant Digital Twin'); available=QApplication.primaryScreen().availableGeometry(); self.resize(min(1510,max(640,available.width()-24)),min(940,max(560,available.height()-48))); self.setStyleSheet(STYLE)
        self.sim=PlantSimulator(); self.data_path=DATA/'solar_dataset.csv'; self.dataset=pd.read_csv(self.data_path) if self.data_path.exists() else generate_dataset(self.data_path)
        if len(self.dataset)!=72000 or self.dataset.panel_id.nunique()!=100: self.dataset=generate_dataset(self.data_path,days=30)
        self.historical_path=DATA/'previous_month.csv'; self.historical_df,self.historical_metadata=load_or_create_previous_month(self.historical_path)
        self.historical_summary=summarize_panels(self.historical_df,'month')
        self.db=PlantDB(ROOT/'database'/'solar_plant.db'); self.db.import_history(self.dataset)
        self.live_session_start=pd.Timestamp.now().isoformat(timespec='seconds')
        self.open_work_orders=set(self.db.query("SELECT DISTINCT panel_id FROM maintenance_records WHERE status='OPEN'").panel_id.tolist())
        repaired=self.db.query("SELECT DISTINCT panel_id FROM maintenance_records WHERE status='COMPLETED'").panel_id.tolist(); self.sim.repaired_panels={int(pid[1:]) for pid in repaired if isinstance(pid,str) and len(pid)==4 and pid.startswith('P')}
        previous_panel_count=int(self.db.get_setting('panel_count','0') or 0)
        if previous_panel_count!=100:
            self.db.set_setting('total_generated_kwh','0'); self.db.set_setting('today_generated_kwh','0')
        self.db.set_setting('panel_count','100')
        self.total_generated_kwh=float(self.db.get_setting('total_generated_kwh','0') or 0)
        today=str(pd.Timestamp.now().date())
        stored_day=self.db.get_setting('today_generation_date',today)
        self.today_generated_kwh=float(self.db.get_setting('today_generated_kwh','0') or 0) if stored_day==today else 0.0
        if stored_day!=today:self.db.set_setting('today_generated_kwh','0')
        self.db.set_setting('today_generation_date',today)
        self.hist=self.dataset; self.model=None; self.metrics=None; self.last_weather='Live weather unavailable'; self.tariff=6.; self.opex=1.5; self.selected='P001'; self.pool=QThreadPool.globalInstance()
        model_path=MODELS/'enhanced_random_forest.joblib'; anomaly_path=MODELS/'isolation_forest.joblib'; metadata_path=MODELS/'model_metadata.json'; self.anomaly_model=None
        trained_for_100=False
        if metadata_path.exists():
            try:
                metadata=json.loads(metadata_path.read_text()); trained_for_100=metadata.get('dataset_rows')==72000 and metadata.get('panel_count')==100
            except Exception:pass
        self.saved_models_available=bool(model_path.exists() and anomaly_path.exists() and trained_for_100)
        eval_path=MODELS/'evaluation_results.json'
        if trained_for_100 and eval_path.exists():
            try:self.metrics=json.loads(eval_path.read_text())
            except Exception:self.metrics=None
        self.nav_names=['Overview Dashboard','Solar Plant Array','Live Monitoring','Power Prediction','Fault Detection','Maintenance Management','Historical Analysis','Weather Information','Revenue & Financial Analytics','Performance Reports','Dataset & ML Models','Settings']
        self.stack=QStackedWidget(); self.pages=[]; self.nav=[]
        root=QWidget(); hl=QHBoxLayout(root); hl.setContentsMargins(0,0,0,0)
        side=QFrame(); side.setObjectName('sidebar'); side.setFixedWidth(238); sv=QVBoxLayout(side); sv.setContentsMargins(18,20,16,16); sv.setSpacing(7); brand=QLabel('☀  SOLAR TWIN'); brand.setStyleSheet('font-size:21px;font-weight:750;color:#127fbc;padding:12px 6px'); sv.addWidget(brand); small=QLabel('PLANT CONTROL CENTER'); small.setObjectName('muted'); sv.addWidget(small)
        for i,name in enumerate(self.nav_names[:9]):
            b=QPushButton(name); b.setObjectName('nav'); b.clicked.connect(lambda checked=False,j=i:self.switch(j)); sv.addWidget(b); self.nav.append(b)
        sv.addStretch(); self.sim_label=QLabel('●  SIMULATION PAUSED'); self.sim_label.setStyleSheet('color:#77899a;padding:10px 6px'); sv.addWidget(self.sim_label); hl.addWidget(side); content=QWidget(); cv=QVBoxLayout(content); cv.setContentsMargins(28,22,28,24); cv.setSpacing(15)
        top=QHBoxLayout(); self.title=QLabel(self.nav_names[0]); self.title.setObjectName('title'); top.addWidget(self.title); top.addStretch(); self.weather_badge=QLabel('WEATHER  •  retrieving'); self.weather_badge.setStyleSheet('color:#226085;background:#dcedf8;padding:10px 15px;border-radius:12px;font-weight:650'); top.addWidget(self.weather_badge); cv.addLayout(top)
        controls=QHBoxLayout(); self.status=QLabel('DEMONSTRATION TELEMETRY   •   100 PANELS   •   GRID CONNECTED'); self.status.setStyleSheet('color:#8494a5;font-size:11px;font-weight:700;letter-spacing:1px'); controls.addWidget(self.status); controls.addStretch()
        self.simulation_controls=[]
        for label,fn in [('Start',self.start),('Pause',self.pause),('Reset',self.reset)]:
            b=QPushButton(label); b.setObjectName('primary' if label=='Start' else ''); b.clicked.connect(fn); controls.addWidget(b); self.simulation_controls.append(b)
        self.speed=QComboBox(); self.speed.addItems(['0.5×','1×','2×','5×']); self.speed.currentIndexChanged.connect(lambda x:self.timer.setInterval([2000,1000,500,200][x])); controls.addWidget(self.speed); cv.addLayout(controls)
        for name in self.nav_names:
            page=QWidget(); self.pages.append(page); self.stack.addWidget(page)
        cv.addWidget(self.stack,1); hl.addWidget(content,1); self.setCentralWidget(root)
        self.timer=QTimer(self); self.timer.setInterval(1000); self.timer.timeout.connect(self.tick); self._build_pages()
        if self.model is not None:
            self.ml_state_label.setText('Trained models loaded • evaluation results available' if self.metrics else 'Trained models loaded • evaluate to populate test scores')
            if self.metrics:self.render_ml_results(self.metrics)
        self.switch(0)
        self.fetch_weather()
        # Joblib model files can be large. Load them after the window is built on a worker thread.
        if self.saved_models_available:
            self.ml_state_label.setText('Loading saved models in background…')
            self._run_ml_worker(self._load_saved_models, self.models_loaded)
    def switch(self,i):
        self.stack.setCurrentIndex(i); self.title.setText(self.nav_names[i]);
        for j,b in enumerate(self.nav):b.setObjectName('active' if i==j else 'nav'); b.style().unpolish(b); b.style().polish(b)
        hist_view=(i==1 and hasattr(self,'array_mode') and self.array_mode.currentIndex()==1)
        if hist_view and self.sim.running:self.pause()
        for button in getattr(self,'simulation_controls',[]):button.setEnabled(not hist_view)
        self.refresh_page(i)
        if i==5:self._refresh_historical_maintenance()
        if i==8:self._refresh_historical_finance()
    def start(self): self.sim.running=True; self.timer.start(); self.sim_label.setText('●  SIMULATION RUNNING')
    def pause(self): self.sim.running=False; self.timer.stop(); self.sim_label.setText('●  SIMULATION PAUSED')
    def reset(self): self.pause(); self.sim.reset(); self.refresh_all()
    def tick(self):
        previous=self.sim.readings.set_index('panel_id').power_kw.to_dict(); self.sim.readings=self.sim.step(); self.sim.readings['history_power']=self.sim.readings.panel_id.map(previous)
        speed=[.5,1,2,5][self.speed.currentIndex()]; elapsed_sim_seconds=self.timer.interval()/1000*speed; increment=self.sim.total_kw*elapsed_sim_seconds/3600
        self.total_generated_kwh+=increment; self.today_generated_kwh+=increment
        self.db.set_setting('total_generated_kwh',f'{self.total_generated_kwh:.9f}')
        self.db.set_setting('today_generated_kwh',f'{self.today_generated_kwh:.9f}')
        self.db.set_setting('today_generation_date',str(pd.Timestamp.now().date()))
        if hasattr(self,'total_trace'): self.total_trace.append(self.total_generated_kwh); self.total_trace=self.total_trace[-600:]
        self.db.append_live(self.sim.readings); self.refresh_all()
    def refresh_all(self):
        for i in range(len(self.pages)):
            if i==6 or (i==1 and hasattr(self,'array_mode') and self.array_mode.currentIndex()==1):continue
            self.refresh_page(i)
    def _set_array_mode(self,index):
        historical=index==1
        if historical:self.pause()
        for button in getattr(self,'simulation_controls',[]):button.setEnabled(not historical or self.stack.currentIndex()!=1)
        self.refresh_page(1)
    def _header(self,page,subtitle):
        v=QVBoxLayout(page); h=QLabel(subtitle); h.setObjectName('muted'); v.addWidget(h); return v
    def _build_pages(self):
        # Overview
        p=self.pages[0]; l=self._header(p,'Live simulated plant telemetry • all values derived from the shared plant state')
        hero=QFrame(); hero.setObjectName('totalHero'); hero.setMinimumHeight(132); hv=QHBoxLayout(hero); hv.setContentsMargins(26,20,28,20); left=QVBoxLayout(); eyebrow=QLabel('TOTAL GENERATED  /  PERSISTENT LIFETIME COUNTER'); eyebrow.setStyleSheet('font-size:11px;font-weight:750;letter-spacing:1.4px;color:#d7f0ff'); left.addWidget(eyebrow); self.total_value_label=QLabel(f'{self.total_generated_kwh:,.4f} kWh'); self.total_value_label.setStyleSheet('font-size:38px;font-weight:750;color:white'); left.addWidget(self.total_value_label); note=QLabel('Starts accumulating when the live simulation is running • saved on this device'); note.setStyleSheet('font-size:12px;color:#ddf3ff'); left.addWidget(note); hv.addLayout(left); hv.addStretch(); live_tag=QLabel('●  LIVE SIMULATION'); live_tag.setStyleSheet('background:#ffffff;color:#126496;padding:10px 14px;border-radius:14px;font-weight:700'); hv.addWidget(live_tag); l.addWidget(hero)
        grid=QGridLayout(); self.kpi_labels=[]
        for ix,(t,unit) in enumerate([('Current Power','kW now'),('Energy Today','kWh'),('Plant Efficiency','%'),('Panels Online','/ 100'),('Inverter Output','kW'),('Operating Status','live')]):
            c=card(t,'—',unit); grid.addWidget(c,0,ix); self.kpi_labels.append(c.findChildren(QLabel)[1])
        l.addLayout(grid); self.overview_chart=pg.PlotWidget(title='LIVE POWER OUTPUT  /  kW'); self.overview_chart.setMinimumHeight(330); self.overview_chart.showGrid(x=True,y=True,alpha=.12); self.overview_curve=self.overview_chart.plot(pen=pg.mkPen('#e8f31b',width=3)); l.addWidget(self.overview_chart,1)
        self.trace=[]; l.addWidget(QLabel('Operating status   •   Grid connected     •   Last update: shared simulator clock     •   Fault count and maintenance queue update live'))
        # Plant digital twin
        p=self.pages[1]; p.setStyleSheet('background:#0a1320;border-radius:16px;'); l=QVBoxLayout(p); l.setContentsMargins(20,18,20,20); head=QLabel('SOLAR ARRAY  /  2D LIVE TELEMETRY'); head.setStyleSheet('font-size:20px;font-weight:750;color:#e7f1ff'); l.addWidget(head)
        line=QLabel('Overhead 10 × 10 array • 100 individually monitored modules • click a module for readings, energy and maintenance history'); line.setStyleSheet('color:#91a9c1'); l.addWidget(line)
        array_controls=QHBoxLayout(); self.array_mode=QComboBox(); self.array_mode.addItems(['Live mode','Historical mode']); self.array_mode.currentIndexChanged.connect(self._set_array_mode); array_controls.addWidget(QLabel('View')); array_controls.addWidget(self.array_mode)
        history_month=self.historical_metadata['period_start'][:7]; self.array_month=QComboBox(); self.array_month.addItem(history_month); self.array_month.currentIndexChanged.connect(lambda _:self.refresh_page(1)); array_controls.addWidget(QLabel('Month')); array_controls.addWidget(self.array_month)
        self.array_date=QComboBox(); self.array_date.addItem('Full month'); self.array_date.addItems(sorted(pd.to_datetime(self.historical_df.timestamp).dt.date.astype(str).unique())); self.array_date.currentIndexChanged.connect(lambda _:self.refresh_page(1)); array_controls.addWidget(QLabel('Date')); array_controls.addWidget(self.array_date)
        self.array_filter=QComboBox(); self.array_filter.addItems(['All panels','Normal panels','Warning panels','Fault panels','Maintenance required']); self.array_filter.currentIndexChanged.connect(lambda _:self.refresh_page(1)); array_controls.addWidget(QLabel('Filter')); array_controls.addWidget(self.array_filter); array_controls.addStretch(); l.addLayout(array_controls)
        split=QHBoxLayout(); aside=QFrame(); aside.setFixedWidth(275); aside.setStyleSheet('background:#101d2c;border:1px solid #243a50;border-radius:13px;'); av=QVBoxLayout(aside); av.setContentsMargins(16,16,16,14)
        self.plant_live_title=QLabel('ARRAY OUTPUT'); self.plant_live_title.setStyleSheet('font-size:11px;font-weight:700;color:#93a9bd;letter-spacing:1px'); av.addWidget(self.plant_live_title)
        self.plant_live_power=QLabel('0.00 kW'); self.plant_live_power.setStyleSheet('font-size:30px;font-weight:750;color:#61c5ff'); av.addWidget(self.plant_live_power)
        self.plant_live_info=QLabel('Grid connected\n100 / 100 modules online'); self.plant_live_info.setStyleSheet('font-size:12px;color:#b3c5d5'); av.addWidget(self.plant_live_info)
        self.plant_power_plot=pg.PlotWidget(title='Array output trend'); self.plant_power_plot.setBackground('#101d2c'); self.plant_power_plot.getAxis('left').setTextPen('#a9bdd0'); self.plant_power_plot.getAxis('bottom').setTextPen('#a9bdd0'); self.plant_power_plot.showGrid(x=True,y=True,alpha=.15); self.plant_power_line=self.plant_power_plot.plot(pen=pg.mkPen('#44c9ff',width=2)); self.plant_trace=[]; av.addWidget(self.plant_power_plot,1)
        legend=QLabel('● Normal     ● Monitor     ● Fault'); legend.setStyleSheet('color:#9eb2c5;font-size:11px'); av.addWidget(legend); split.addWidget(aside)
        self.plant_map=PlantMap(); self.plant_map.selected.connect(self.panel_detail); split.addWidget(self.plant_map,1); l.addLayout(split,1)
        # Monitoring
        p=self.pages[2]; l=self._header(p,'Live readings for all 100 independent panel sensors • filter state and select a row for detail.'); self.monitor_filter=QComboBox(); self.monitor_filter.addItems(['All panels','Normal','Warning','Fault']); self.monitor_filter.currentIndexChanged.connect(lambda _:self.refresh_page(2)); l.addWidget(self.monitor_filter); self.monitor_table=self._table(l); self.monitor_table.cellClicked.connect(lambda r,c:self.panel_detail(self.monitor_table.item(r,0).text()))
        # Prediction
        p=self.pages[3]; pred_scroll=QScrollArea(); pred_scroll.setWidgetResizable(True); pred_scroll.setFrameShape(QFrame.Shape.NoFrame); pred_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); pred_content=QWidget(); l=self._header(pred_content,'Machine Learning Performance • chronological 80/20 holdout • simulated panel data, not physical plant measurements.')
        controls=QHBoxLayout()
        self.train_button=QPushButton('Train Models'); self.train_button.setObjectName('primary'); self.train_button.clicked.connect(self.train); controls.addWidget(self.train_button)
        self.evaluate_button=QPushButton('Evaluate Models'); self.evaluate_button.clicked.connect(self.evaluate); controls.addWidget(self.evaluate_button)
        self.compare_button=QPushButton('Compare Models'); self.compare_button.clicked.connect(self.compare_models); controls.addWidget(self.compare_button)
        self.ml_state_label=QLabel('Models unavailable — train to generate genuine test metrics'); self.ml_state_label.setObjectName('muted'); controls.addWidget(self.ml_state_label,1); l.addLayout(controls)
        self.ml_progress=QProgressBar(); self.ml_progress.setRange(0,0); self.ml_progress.hide(); l.addWidget(self.ml_progress)
        self.pred_note=QLabel(''); l.addWidget(self.pred_note)
        self.ml_summary=QLabel('Dataset: 72,000 rows • training/test split and scores appear here after training or evaluation.'); self.ml_summary.setWordWrap(True); l.addWidget(self.ml_summary)
        self.comparison_chart=pg.PlotWidget(title='Chronological holdout comparison • MAE and RMSE (kW)'); self.comparison_chart.setMinimumHeight(250); self.comparison_chart.showGrid(y=True,alpha=.12); self.comparison_chart.addLegend(); self.comparison_chart.getAxis('bottom').setTicks([[(0,'MAE'),(1,'RMSE')]])
        self.rf_bars=pg.BarGraphItem(x=[-.2,.8],height=[0,0],width=.34,brush='#49c6d2'); self.fewrf_bars=pg.BarGraphItem(x=[.2,1.2],height=[0,0],width=.34,brush='#efbd55'); self.comparison_chart.addItem(self.rf_bars); self.comparison_chart.addItem(self.fewrf_bars); self.comparison_chart.addLegend().addItem(self.rf_bars,'Random Forest'); self.comparison_chart.addLegend().addItem(self.fewrf_bars,'FEWRF'); l.addWidget(self.comparison_chart)
        self.pred_chart=pg.PlotWidget(title='Plant actual vs predicted power'); self.pred_chart.addLegend(); self.pred_chart.setMinimumHeight(360); self.pred_chart.showGrid(x=True,y=True,alpha=.12); self.pred_actual=self.pred_chart.plot(name='Actual',pen=pg.mkPen('#49c6d2',width=2)); self.predicted=self.pred_chart.plot(name='Predicted',pen=pg.mkPen('#efbd55',width=2)); self.pred_trace=[]; self.actual_trace=[]; l.addWidget(self.pred_chart)
        self.error_chart=pg.PlotWidget(title='Live prediction error by panel  /  actual − predicted (kW)'); self.error_chart.setMinimumHeight(300); self.error_chart.showGrid(x=True,y=True,alpha=.12); self.error_curve=self.error_chart.plot(pen=pg.mkPen('#ed705b',width=2)); l.addWidget(self.error_chart)
        self.pred_table=self._table(l); self.pred_table.setMinimumHeight(320)
        pred_scroll.setWidget(pred_content); pred_layout=QVBoxLayout(p); pred_layout.setContentsMargins(0,0,0,0); pred_layout.addWidget(pred_scroll)
        # Faults
        p=self.pages[4]; l=self._header(p,'Isolation Forest flags plus engineering rules • compare actual output with the selected model prediction.'); self.fault_summary=QLabel('No live anomaly assessment yet.'); l.addWidget(self.fault_summary); self.fault_table=self._table(l)
        # Maintenance: keep the current live work-order controls intact and isolate the read-only archive.
        p=self.pages[5]; l=self._header(p,'Live work orders are created for warning and faulty panels. Historical assessments are read-only and come from the separate archived month.'); self.maint_tabs=QTabWidget(); live_page=QWidget(); live_layout=QVBoxLayout(live_page); self.maint_filter=QComboBox(); self.maint_filter.addItems(['All panels','Normal panels','Warning panels','Faulty panels','Maintenance required']); self.maint_filter.currentIndexChanged.connect(lambda _:self.refresh_page(5)); live_layout.addWidget(self.maint_filter); self.maint_table=self._table(live_layout); self.maint_table.cellClicked.connect(lambda r,c:self.panel_detail(self.maint_table.item(r,0).text())); self.complete_maintenance=QPushButton('Complete selected maintenance'); self.complete_maintenance.clicked.connect(self.complete_work_order); live_layout.addWidget(self.complete_maintenance); self.maint_tabs.addTab(live_page,'Live Maintenance')
        history_page=QWidget(); hist_layout=QVBoxLayout(history_page); hist_banner=QLabel(f"READ-ONLY SYNTHETIC ARCHIVE • {self.historical_metadata['period_start']} to {self.historical_metadata['period_end']} • no historical work-order log was present; maintenance flags below are derived assessments."); hist_banner.setWordWrap(True); hist_layout.addWidget(hist_banner)
        hist_controls=QHBoxLayout(); self.maint_history_filter=QComboBox(); self.maint_history_filter.addItems(['All Panels','Normal Panels','Warning Panels','Fault Panels','Maintenance Required']); self.maint_history_filter.currentIndexChanged.connect(self._refresh_historical_maintenance); hist_controls.addWidget(self.maint_history_filter); self.maint_history_search=QLineEdit(); self.maint_history_search.setPlaceholderText('Search panel ID'); self.maint_history_search.textChanged.connect(self._refresh_historical_maintenance); hist_controls.addWidget(self.maint_history_search); hist_layout.addLayout(hist_controls)
        self.maint_history_table=self._table(hist_layout); self.maint_history_table.cellClicked.connect(lambda r,c:self.panel_detail(self.maint_history_table.item(r,0).text(),historical=True,history_period='month')); self.maint_tabs.addTab(history_page,'Historical Records'); l.addWidget(self.maint_tabs,1)
        # Historical Analysis is backed only by the completed-month archive.
        p=self.pages[6]; l=self._header(p,f"Completed previous month • {self.historical_metadata['period_start']} through {self.historical_metadata['period_end']} • {len(self.historical_df):,} hourly panel records • synthetic demo archive, separate from live telemetry.")
        hist_scroll=QScrollArea(); hist_scroll.setWidgetResizable(True); hist_content=QWidget(); hist_v=QVBoxLayout(hist_content)
        self.history_cards=QGridLayout(); self.history_metric_labels=[]; self.history_card_titles=[]
        for ix,(title,unit) in enumerate([('Monthly energy','kWh'),('Daily average','kWh/day'),('Maximum day','kWh'),('Minimum day','kWh'),('Normal panels','panels'),('Warning panels','panels'),('Fault panels','panels'),('Maintenance review','panels')]):
            c=card(title,'—',unit); self.history_cards.addWidget(c,ix//4,ix%4); self.history_card_titles.append(c.findChildren(QLabel)[0]); self.history_metric_labels.append(c.findChildren(QLabel)[1])
        hist_v.addLayout(self.history_cards)
        controls=QHBoxLayout(); self.history_date=QComboBox(); self.history_date.addItem('Full month'); self.history_date.addItems(sorted(pd.to_datetime(self.historical_df.timestamp).dt.date.astype(str).unique())); self.history_date.currentIndexChanged.connect(self._refresh_historical_analysis); controls.addWidget(QLabel('Period')); controls.addWidget(self.history_date)
        self.history_filter=QComboBox(); self.history_filter.addItems(['All Panels','Normal Panels','Warning Panels','Fault Panels','Maintenance Required']); self.history_filter.currentIndexChanged.connect(self._refresh_historical_analysis); controls.addWidget(QLabel('Condition')); controls.addWidget(self.history_filter)
        self.history_search=QLineEdit(); self.history_search.setPlaceholderText('Search P001–P100'); self.history_search.textChanged.connect(self._refresh_historical_analysis); controls.addWidget(self.history_search); self.history_panel=QComboBox(); self.history_panel.addItems(['Entire plant']+[f'P{i:03}' for i in range(1,101)]); self.history_panel.currentIndexChanged.connect(self._refresh_historical_analysis); controls.addWidget(QLabel('Trend panel')); controls.addWidget(self.history_panel); hist_v.addLayout(controls)
        chart_grid=QGridLayout(); self.history_charts={}
        for index,(key,title) in enumerate([('daily','Daily plant energy / kWh'),('compare','Panel generation comparison'),('panel','Selected panel hourly power / kW'),('expected','Expected vs actual power / kW'),('efficiency','Panel efficiency / %'),('faults','Warning and fault observations'),('temperature','Daily average temperature / °C'),('maintenance','Maintenance assessment activity')]):
            plot=pg.PlotWidget(title=title); plot.showGrid(x=True,y=True,alpha=.13); plot.setMinimumHeight(185); self.history_charts[key]=plot; chart_grid.addWidget(plot,index//2,index%2)
        hist_v.addLayout(chart_grid); self.history_summary=QLabel(); hist_v.addWidget(self.history_summary); self.history_table=self._table(hist_v); self.history_table.cellClicked.connect(lambda r,c:self.panel_detail(self.history_table.item(r,0).text(),historical=True)); hist_scroll.setWidget(hist_content); l.addWidget(hist_scroll,1)
        # Weather
        p=self.pages[7]; p.setStyleSheet('background:#0b1420;border-radius:16px;'); weather_scroll=QScrollArea(); weather_scroll.setWidgetResizable(True); weather_scroll.setFrameShape(QFrame.Shape.NoFrame); weather_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); weather_content=QWidget(); l=QVBoxLayout(weather_content); l.setContentsMargins(12,12,12,12); l.setSpacing(14)
        wh=QHBoxLayout(); wh_title=QLabel('WEATHER CENTER'); wh_title.setStyleSheet('font-size:20px;font-weight:750;color:#e9f2fa'); wh.addWidget(wh_title); wh.addStretch(); self.weather_city=QLineEdit('Delhi'); self.weather_city.setPlaceholderText('Search city'); self.weather_city.setFixedWidth(260); wh.addWidget(self.weather_city); search=QPushButton('Search city'); search.clicked.connect(self.search_weather_city); wh.addWidget(search); refresh=QPushButton('Refresh current'); refresh.clicked.connect(self.fetch_weather); wh.addWidget(refresh); l.addLayout(wh)
        hero=QFrame(); hero.setStyleSheet('background:#111f30;border:1px solid #263d54;border-radius:15px;'); hg=QGridLayout(hero); hg.setContentsMargins(24,18,24,18); self.weather_place=QLabel('Delhi'); self.weather_place.setStyleSheet('font-size:22px;font-weight:700;color:#ecf5ff'); hg.addWidget(self.weather_place,0,0); self.weather_temperature=QLabel('--°C'); self.weather_temperature.setMinimumHeight(78); self.weather_temperature.setMinimumWidth(180); self.weather_temperature.setAlignment(Qt.AlignmentFlag.AlignVCenter|Qt.AlignmentFlag.AlignLeft); self.weather_temperature.setStyleSheet('font-size:48px;font-weight:750;color:#f3f8fd'); hg.addWidget(self.weather_temperature,1,0); self.weather_condition=QLabel('Waiting for live weather'); self.weather_condition.setWordWrap(True); self.weather_condition.setMinimumHeight(30); self.weather_condition.setStyleSheet('font-size:15px;color:#a7bfd3'); hg.addWidget(self.weather_condition,2,0); self.weather_updated=QLabel('LIVE DATA  •  OPEN-METEO'); self.weather_updated.setStyleSheet('color:#69caff;font-size:11px;font-weight:700'); hg.addWidget(self.weather_updated,0,1,1,3); self.weather_hero_stats=[]
        for ix,label in enumerate(['Feels like','Humidity','Wind','Precipitation']):
            v=QLabel(f'{label}\n--'); v.setMinimumHeight(54); v.setWordWrap(True); v.setStyleSheet('background:#17283b;border-radius:10px;padding:12px;color:#dbe9f6;font-size:13px'); hg.addWidget(v,1+ix//2,1+ix%2); self.weather_hero_stats.append(v)
        self.weather_icon=QLabel('☀'); self.weather_icon.setAlignment(Qt.AlignmentFlag.AlignCenter); self.weather_icon.setStyleSheet('font-size:68px;color:#ffc84c'); hg.addWidget(self.weather_icon,1,3,2,1)
        l.addWidget(hero)
        statrow=QHBoxLayout(); self.weather_extra=[]
        for title in ['UV index','Sunrise','Sunset','Rain chance']:
            c=card(title,'--','Live weather'); c.setStyleSheet('QFrame#card {background:#111f30;border:1px solid #263d54;} QLabel#muted {color:#94abc0;} QLabel#metric {color:#eaf4fc;}'); statrow.addWidget(c); self.weather_extra.append(c.findChildren(QLabel)[1])
        l.addLayout(statrow)
        forecasts=QHBoxLayout(); self.forecast_cards=[]
        for _ in range(7):
            c=card('—','—','—'); c.setStyleSheet('QFrame#card {background:#111f30;border:1px solid #263d54;} QLabel#muted {color:#94abc0;} QLabel#metric {color:#eaf4fc;}'); forecasts.addWidget(c); self.forecast_cards.append(c.findChildren(QLabel))
        l.addLayout(forecasts); self.weather_chart=pg.PlotWidget(title='Next 24 hours  /  temperature and precipitation chance'); self.weather_chart.setMinimumHeight(320); self.weather_chart.setBackground('#111f30'); self.weather_chart.getAxis('left').setTextPen('#b0c4d5'); self.weather_chart.getAxis('bottom').setTextPen('#b0c4d5'); self.weather_chart.showGrid(x=True,y=True,alpha=.14); l.addWidget(self.weather_chart,1); weather_scroll.setWidget(weather_content); weather_layout=QVBoxLayout(p); weather_layout.setContentsMargins(0,0,0,0); weather_layout.addWidget(weather_scroll)
        # Finance
        p=self.pages[8]; l=self._header(p,'Live and completed-month financial views use separate energy totals and separate tariff inputs.'); self.finance_tabs=QTabWidget()
        live_scroll=QScrollArea(); live_scroll.setWidgetResizable(True); live_scroll.setFrameShape(QFrame.Shape.NoFrame); live_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); live_finance=QWidget(); live_layout=QVBoxLayout(live_finance); form=QFormLayout(); self.tariff_input=QDoubleSpinBox(); self.tariff_input.setMaximum(1000); self.tariff_input.setMinimumWidth(250); self.tariff_input.setValue(self.tariff); self.tariff_input.setSuffix(' ₹ / kWh'); self.tariff_input.valueChanged.connect(lambda _:self.refresh_page(8)); self.opex_input=QDoubleSpinBox(); self.opex_input.setMaximum(10000000); self.opex_input.setMinimumWidth(250); self.opex_input.setValue(self.opex); self.opex_input.setSuffix(' ₹ / day'); self.opex_input.valueChanged.connect(lambda _:self.refresh_page(8)); form.addRow('Assumed selling tariff',self.tariff_input); form.addRow('Assumed operating expense',self.opex_input); live_layout.addLayout(form); self.finance_cards=QGridLayout(); self.finance_values=[]
        for i,t in enumerate(['Energy generated','Gross revenue','Operating expense','Maintenance estimate','Energy loss','Net operating estimate']):
            c=card(t,'—','Live demonstration'); self.finance_cards.addWidget(c,i//3,i%3); self.finance_values.append(c.findChildren(QLabel)[1])
        live_scroll.setWidget(live_finance); live_scroll.setFrameShape(QFrame.Shape.NoFrame); live_layout.addLayout(self.finance_cards); self.opex_input.setValue(1.5); self.opex_input.setSuffix(' ₹ / kWh'); self.finance_chart=pg.PlotWidget(title='Cumulative live simulation generation'); self.finance_chart.setMinimumHeight(300); self.total_trace=[self.total_generated_kwh]; self.finance_energy_line=self.finance_chart.plot(pen=pg.mkPen('#1982bb',width=3),name='Cumulative kWh'); live_layout.addWidget(self.finance_chart,1); self.finance_tabs.addTab(live_scroll,'Live Financial Analytics')
        hist_fin_scroll=QScrollArea(); hist_fin_scroll.setWidgetResizable(True); hist_fin_scroll.setFrameShape(QFrame.Shape.NoFrame); hist_fin_scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff); historic_finance=QWidget(); history_fin_layout=QVBoxLayout(historic_finance); finance_note=QLabel(f"PREVIOUS COMPLETED MONTH • {self.historical_metadata['period_start']} to {self.historical_metadata['period_end']} • synthetic demo archive, isolated from live revenue."); finance_note.setWordWrap(True); history_fin_layout.addWidget(finance_note)
        hist_form=QFormLayout(); self.hist_tariff_input=QDoubleSpinBox(); self.hist_tariff_input.setRange(0,1000000); self.hist_tariff_input.setMinimumWidth(270); self.hist_tariff_input.setValue(self.tariff); self.hist_tariff_input.setSuffix(' ₹ / kWh'); self.hist_tariff_input.valueChanged.connect(self._refresh_historical_finance); self.hist_opex_input=QDoubleSpinBox(); self.hist_opex_input.setRange(0,1000000); self.hist_opex_input.setMinimumWidth(270); self.hist_opex_input.setValue(1.5); self.hist_opex_input.setSuffix(' ₹ / kWh'); self.hist_opex_input.valueChanged.connect(self._refresh_historical_finance); hist_form.addRow('Historical selling tariff',self.hist_tariff_input); hist_form.addRow('Operating expense assumption',self.hist_opex_input); history_fin_layout.addLayout(hist_form)
        self.hist_finance_cards=QGridLayout(); self.hist_finance_values=[]
        for i,t in enumerate(['Monthly energy','Daily average','Gross revenue','Operating expense','Maintenance estimate','Energy loss (4%)','Estimated profit']):
            c=card(t,'—','Previous month'); self.hist_finance_cards.addWidget(c,i//3,i%3); self.hist_finance_values.append(c.findChildren(QLabel)[1])
        hist_fin_scroll.setWidget(historic_finance); history_fin_layout.addLayout(self.hist_finance_cards); self.hist_finance_energy_chart=pg.PlotWidget(title='Daily historical energy / kWh'); self.hist_finance_energy_chart.setMinimumHeight(300); self.hist_finance_energy_chart.showGrid(x=True,y=True,alpha=.14); history_fin_layout.addWidget(self.hist_finance_energy_chart,1); self.hist_finance_chart=pg.PlotWidget(title='Daily historical gross revenue / ₹'); self.hist_finance_chart.setMinimumHeight(300); self.hist_finance_chart.showGrid(x=True,y=True,alpha=.14); history_fin_layout.addWidget(self.hist_finance_chart,1); self.finance_tabs.addTab(hist_fin_scroll,'Previous Month Financial Analytics'); l.addWidget(self.finance_tabs,1)
        # Analytics / report
        p=self.pages[9]; l=self._header(p,'Performance analytics and report export, calculated from the stored historical dataset.'); self.analytics_chart=pg.PlotWidget(title='Daily generation and panel performance'); l.addWidget(self.analytics_chart,1); self.top_panels=QLabel(); l.addWidget(self.top_panels); row=QHBoxLayout(); self.report_kind=QComboBox(); self.report_kind.addItems(['Daily generation','Panel performance','Fault observations','Maintenance assessment','Financial summary','ML evaluation']); row.addWidget(self.report_kind)
        for fmt in ['CSV','PDF']:
            b=QPushButton(f'Export report • {fmt}'); b.clicked.connect(lambda checked=False,f=fmt:self.export_report(f)); row.addWidget(b)
        l.addLayout(row)
        # ML
        p=self.pages[10]; l=self._header(p,'Generate 21,600 synthetic hourly panel records, inspect feature columns, and train/evaluate real scikit-learn models.'); self.dataset_label=QLabel(f"{len(self.dataset):,} historical panel-hour records • {self.data_path}"); l.addWidget(self.dataset_label); self.ml_status=QLabel('Models: '+('FEWRF loaded' if self.model else 'Not trained')); l.addWidget(self.ml_status); b=QPushButton('Train baseline, FEWRF and Isolation Forest'); b.setObjectName('primary'); b.clicked.connect(self.train); l.addWidget(b); self.ml_bar=QProgressBar(); self.ml_bar.setRange(0,0); self.ml_bar.hide(); l.addWidget(self.ml_bar); self.ml_results=QLabel(''); l.addWidget(self.ml_results); self.data_table=self._table(l); self.data_table.setMaximumHeight(290)
        # Settings
        p=self.pages[11]; l=self._header(p,'Plant and weather settings. Weather location uses latitude and longitude.'); f=QFormLayout(); self.lat=QDoubleSpinBox(); self.lat.setRange(-90,90); self.lat.setValue(28.6139); self.lon=QDoubleSpinBox(); self.lon.setRange(-180,180); self.lon.setValue(77.209); self.site=QLineEdit('Delhi demonstration site'); f.addRow('Site label',self.site); f.addRow('Latitude',self.lat); f.addRow('Longitude',self.lon); l.addLayout(f); b=QPushButton('Save location and refresh weather'); b.clicked.connect(self.fetch_weather); l.addWidget(b); l.addStretch()
        self._fill_table(self.data_table,self.dataset.head(15),list(self.dataset.columns))
    def _table(self,layout):
        t=QTableWidget(); t.setAlternatingRowColors(True); t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers); t.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch); layout.addWidget(t,1); return t
    def _fill_table(self,table,df,cols):
        table.clear(); table.setColumnCount(len(cols)); table.setHorizontalHeaderLabels(cols); table.setRowCount(len(df))
        for i,(_,r) in enumerate(df.iterrows()):
            for j,c in enumerate(cols):
                val=r.get(c,'');
                if isinstance(val,(float,np.floating)): val=f'{val:.3f}'
                table.setItem(i,j,QTableWidgetItem(str(val)))
    def predictions(self,df):
        if self.model is None:return np.array([r.power_kw/max(.45,r.health_factor) for _,r in df.iterrows()])
        x=df.copy(); x['hour']=x['hour'] if 'hour' in x else pd.to_datetime(x.timestamp).dt.hour; x['hour_sin']=np.sin(2*np.pi*x.hour/24) if 'hour_sin' not in x else x.hour_sin; x['hour_cos']=np.cos(2*np.pi*x.hour/24) if 'hour_cos' not in x else x.hour_cos; x['panel_num']=x.panel_id.str[1:].astype(int); x['history_power']=x.get('history_power',0); x['irr_temp']=x.irradiance*(1-.004*(x.panel_temp-25));
        model_features=list(getattr(self.model,'feature_names_in_',FEATURES))
        return np.maximum(0,self.model.predict(x[model_features].fillna(0)))
    def anomalies(self,df):
        if self.anomaly_model is None:return np.zeros(len(df),dtype=bool)
        x=df.copy(); x['hour']=x['hour'] if 'hour' in x else pd.to_datetime(x.timestamp).dt.hour; x['hour_sin']=np.sin(2*np.pi*x.hour/24) if 'hour_sin' not in x else x.hour_sin; x['hour_cos']=np.cos(2*np.pi*x.hour/24) if 'hour_cos' not in x else x.hour_cos; x['panel_num']=x.panel_id.str[1:].astype(int); x['history_power']=x.get('history_power',0); x['irr_temp']=x.irradiance*(1-.004*(x.panel_temp-25))
        x['power_kw']=x.power_kw
        return self.anomaly_model.predict(x[FEATURES+['power_kw']].fillna(0))<0
    def refresh_page(self,i):
        df=self.sim.readings
        if i==0:
            nominal=(df.irradiance*.204/1000).sum(); efficiency=100*df.power_kw.sum()/max(nominal,.01)
            self.total_value_label.setText(f'{self.total_generated_kwh:,.4f} kWh')
            vals=[f'{self.sim.total_kw:.2f}',f'{self.today_generated_kwh:.4f}',f'{efficiency:.1f}',str(int((df.power_w>5).sum())),f'{self.sim.total_kw*.965:.2f}','ONLINE']
            for a,v in zip(self.kpi_labels,vals):a.setText(v)
            self.trace.append(self.sim.total_kw); self.trace=self.trace[-90:]; self.overview_curve.setData(self.trace)
        elif i==1:
            live=self.array_mode.currentIndex()==0
            if live:
                display=df; self.plant_history_data=None; self.plant_history_month_data=None; plant_kw=float(df.power_kw.sum()); energy=self.total_generated_kwh; mode_label='LIVE OUTPUT'
                self.plant_trace.append(plant_kw); self.plant_trace=self.plant_trace[-90:]
            else:
                month=self.array_month.currentText(); month_mask=pd.to_datetime(self.historical_df.timestamp).dt.strftime('%Y-%m')==month; month_data=self.historical_df.loc[month_mask].copy(); self.plant_history_month_data=month_data; chosen_date=self.array_date.currentText()
                if chosen_date=='Full month': self.plant_history_data=month_data; display=summarize_panels(month_data,'month'); mode_label=f'{month} MONTHLY ENERGY'; self.plant_trace=month_data.assign(date=pd.to_datetime(month_data.timestamp).dt.date).groupby('date').energy_kwh.sum().tail(90).tolist()
                else: self.plant_history_data=month_data[pd.to_datetime(month_data.timestamp).dt.date.astype(str)==chosen_date].copy(); display=summarize_panels(self.plant_history_data,'day'); mode_label=f'{chosen_date} DAILY ENERGY'; self.plant_trace=self.plant_history_data.groupby('timestamp').energy_kwh.sum().tail(90).tolist()
                plant_kw=float(display.power_w.sum()/1000) if not display.empty else 0.0; energy=float(display.energy_kwh.sum()) if not display.empty else 0.0
            required_ids=set(display.loc[display.maintenance_required,'panel_id']) if (not live and not display.empty) else (set() if not live else self.open_work_orders)
            self.plant_map.total_generated=energy; self.plant_map.set_data(display,live_mode=live,maintenance_ids=required_ids,panel_filter=self.array_filter.currentText())
            self.plant_live_power.setText(f'{plant_kw:.2f} kW' if live else f'{energy:.2f} kWh'); self.plant_live_title.setText(mode_label)
            if live:self.plant_live_info.setText(f"Incoming power {self.sim.total_kw:.2f} kW\nActive {int((display.power_w>5).sum())}/100  •  Faults {int(display.fault_status.sum())}\nDC volts {display.voltage.mean()*10:.0f} V  •  Current {display.current.sum()/10:.1f} A")
            else:self.plant_live_info.setText(f"Average output {plant_kw:.2f} kW  •  {int((display.power_w>5).sum())}/100 active\nAverage DC bus {display.voltage.mean()*10:.0f} V\n{int(display.maintenance_required.sum())} historical review flags")
            self.plant_power_line.setData(self.plant_trace)
        elif i==2:
            d=df.copy(); ix=self.monitor_filter.currentIndex(); d=d if ix==0 else d[d.condition==['','NORMAL','WARNING','FAULT'][ix]]; self._fill_table(self.monitor_table,d,['panel_id','power_w','voltage','current','irradiance','panel_temp','efficiency_pct','ambient_temp','humidity','wind_speed','inverter_efficiency','grid_status','condition'])
        elif i==3:
            pred=self.predictions(df); self.pred_note.setText(f"Model: {'FEWRF' if self.model else 'Engineering estimate'}  •  Predicted array output {pred.sum():.2f} kW across 100 panels  •  panel-level predictions summed to plant level")
            self.actual_trace.append(self.sim.total_kw); self.pred_trace.append(pred.sum()); self.actual_trace=self.actual_trace[-300:]; self.pred_trace=self.pred_trace[-300:]; self.pred_actual.setData(self.actual_trace); self.predicted.setData(self.pred_trace); self.error_curve.setData(np.arange(len(df)),df.power_kw.to_numpy()-pred)
            panel_predictions=df[['panel_id','power_w']].copy(); panel_predictions['predicted_w']=pred*1000; panel_predictions['error_w']=panel_predictions.power_w-panel_predictions.predicted_w; panel_predictions['status']=np.where(panel_predictions.error_w < -np.maximum(panel_predictions.predicted_w*.2,20),'LOW OUTPUT','NORMAL'); self._fill_table(self.pred_table,panel_predictions,['panel_id','power_w','predicted_w','error_w','status'])
        elif i==4:
            prediction=self.predictions(df); anomaly_flags=self.anomalies(df); faults=assess(df,prediction,anomaly_flags); detector='Isolation Forest active' if self.anomaly_model is not None else 'Isolation Forest not trained; engineering rules active'; self.fault_summary.setText(f"{detector}  •  {int(anomaly_flags.sum())}/100 ML anomalies ({anomaly_flags.mean()*100:.1f}%)  •  {len(faults)} panels require attention  •  selected model: {'FEWRF/RF' if self.model is not None else 'engineering estimate'}"); self._fill_table(self.fault_table,pd.DataFrame(faults,columns=['panel_id','category','severity','actual_kw','expected_kw','deviation_pct','recommendation','timestamp']),['panel_id','category','severity','actual_kw','expected_kw','deviation_pct','recommendation','timestamp'])
        elif i==5:
            pred=self.predictions(df); anomaly_flags=self.anomalies(df); d=df.copy(); d['predicted_kw']=pred; d['performance_pct']=100*d.power_kw/np.maximum(pred,.01); d['ml_anomaly']=anomaly_flags; d['maintenance_status']=np.where((d.fault_status==1)|d.ml_anomaly,'FAULT',np.where((d.condition=='WARNING')|(d.performance_pct<93),'WARNING','NORMAL')); d['recommendation']=np.where(d.maintenance_status=='FAULT','Compare actual output to model; inspect sensor, shading and DC connection',np.where(d.maintenance_status=='WARNING','Clean panel and inspect shading/connection','Routine inspection'))
            for row in d[d.maintenance_status.isin(['FAULT','WARNING'])].itertuples():
                if row.panel_id not in self.open_work_orders:
                    with self.db.connect() as c:c.execute('INSERT INTO maintenance_records(timestamp,panel_id,status,recommendation,notes) VALUES(?,?,?,?,?)',(row.timestamp,row.panel_id,'OPEN',row.recommendation,f"Auto-created for {row.maintenance_status.lower()} condition; output {row.power_w:.0f} W"))
                    self.open_work_orders.add(row.panel_id)
            ix=self.maint_filter.currentIndex(); masks=[pd.Series(True,index=d.index),d.maintenance_status=='NORMAL',d.maintenance_status=='WARNING',d.maintenance_status=='FAULT',d.maintenance_status.isin(['WARNING','FAULT'])]; d=d[masks[ix]]; d['work_order']=d.panel_id.map(lambda pid:'OPEN' if pid in self.open_work_orders else '—'); self._fill_table(self.maint_table,d,['panel_id','power_w','predicted_kw','efficiency_pct','panel_temp','condition','maintenance_status','work_order','recommendation'])
        elif i==6:
            self._refresh_historical_analysis()
        elif i==7: pass
        elif i==8:
            tariff=self.tariff_input.value(); opex=self.opex_input.value(); energy=self.total_generated_kwh; gross=energy*tariff; operating=energy*opex; maintenance=gross*.025; lost_energy=energy*.04; loss=lost_energy*tariff; vals=[f'{energy:,.4f} kWh',f'₹{gross:,.2f}',f'₹{operating:,.2f}',f'₹{maintenance:,.2f}',f'{lost_energy:,.4f} kWh / ₹{loss:,.2f}',f'₹{gross-operating-maintenance:,.2f}'];
            for a,v in zip(self.finance_values,vals):a.setText(v)
            self.finance_energy_line.setData(self.total_trace); self.finance_chart.setTitle(f'Cumulative generation {energy:.4f} kWh  •  tariff ₹{tariff:.2f}/kWh')
        elif i==9:
            day=self.dataset.groupby(pd.to_datetime(self.dataset.timestamp).dt.date).power_kw.sum(); self.analytics_chart.clear(); self.analytics_chart.plot(list(range(len(day))),day.values,pen=pg.mkPen('#49c6d2',width=2)); panel=self.dataset.groupby('panel_id').power_kw.mean().sort_values(ascending=False); self.top_panels.setText('Top panels: '+', '.join(f'{k} ({v:.3f} kW avg)' for k,v in panel.head(5).items())+'\nLowest: '+', '.join(f'{k} ({v:.3f} kW avg)' for k,v in panel.tail(5).items()))
    def _history_period(self):
        chosen=self.history_date.currentText()
        if chosen=='Full month': return self.historical_df.copy(),'month'
        d=self.historical_df[pd.to_datetime(self.historical_df.timestamp).dt.date.astype(str)==chosen].copy()
        return d,'day'
    def _refresh_historical_analysis(self):
        if not hasattr(self,'history_charts'):return
        frame,period=self._history_period(); summary=summarize_panels(frame,period); full_daily=self.historical_df.assign(date=pd.to_datetime(self.historical_df.timestamp).dt.date).groupby('date').energy_kwh.sum()
        selected_energy=float(frame.energy_kwh.sum()); day_mode=period=='day'; counts=summary.condition.value_counts()
        metrics=[f'{selected_energy:,.2f}',f'{full_daily.mean():,.2f}',f'{full_daily.max():,.2f}',f'{full_daily.min():,.2f}',str(int(counts.get('NORMAL',0))),str(int(counts.get('WARNING',0))),str(int(counts.get('FAULT',0))),str(int(summary.maintenance_required.sum()))]
        titles=['Selected-day energy' if day_mode else 'Monthly energy','Month daily average','Maximum daily','Minimum daily','Normal panels','Warning panels','Fault panels','Maintenance review']
        for title_label,title,value_label,value in zip(getattr(self,'history_card_titles',[]),titles,self.history_metric_labels,metrics):title_label.setText(title); value_label.setText(value)
        filt=self.history_filter.currentText(); masks={'Normal Panels':summary.condition.eq('NORMAL'),'Warning Panels':summary.condition.eq('WARNING'),'Fault Panels':summary.condition.eq('FAULT'),'Maintenance Required':summary.maintenance_required}
        shown=summary[masks[filt]] if filt in masks else summary.copy(); query=self.history_search.text().strip().upper()
        if query:shown=shown[shown.panel_id.str.contains(query,regex=False)]
        self._fill_table(self.history_table,shown,['panel_id','energy_kwh','average_power_w','average_temp_c','efficiency_pct','condition','maintenance_required'])
        for table_row,panel_id in enumerate(shown.panel_id):
            self.history_table.setItem(table_row,6,QTableWidgetItem('REVIEW' if shown.iloc[table_row].maintenance_required else '—'))
        daily=frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby('date').energy_kwh.sum(); plots=self.history_charts
        plots['daily'].clear(); plots['daily'].plot(np.arange(len(daily)),daily.to_numpy(),pen=pg.mkPen('#53c9ee',width=2),symbol='o',symbolSize=4)
        plots['compare'].clear(); top=shown.sort_values('energy_kwh',ascending=False).head(10); plots['compare'].plot(np.arange(len(top)),top.energy_kwh.to_numpy(),pen=pg.mkPen('#69d8a6',width=2),symbol='o',symbolSize=5)
        panel=self.history_panel.currentText(); panel_id=panel if panel!='Entire plant' else (shown.panel_id.iloc[0] if not shown.empty else 'P001'); panel_data=frame[frame.panel_id==panel_id].sort_values('timestamp')
        for key in ('panel','expected'):
            plots[key].clear()
        if not panel_data.empty:
            plots['panel'].plot(np.arange(len(panel_data)),panel_data.power_kw.to_numpy(),pen=pg.mkPen('#53c9ee',width=2),name='Actual')
            plots['expected'].plot(np.arange(len(panel_data)),panel_data.expected_power_kw.to_numpy(),pen=pg.mkPen('#e8b64d',width=2),name='Expected')
            plots['expected'].plot(np.arange(len(panel_data)),panel_data.power_kw.to_numpy(),pen=pg.mkPen('#53c9ee',width=2),name='Actual')
        plots['efficiency'].clear(); eff=shown.sort_values('efficiency_pct',ascending=False).head(10); plots['efficiency'].plot(np.arange(len(eff)),eff.efficiency_pct.to_numpy(),pen=pg.mkPen('#c99cff',width=2),symbol='o',symbolSize=5)
        trends=frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby('date').agg(warnings=('condition',lambda s:int((s=='WARNING').sum())),faults=('fault_status','sum'))
        plots['faults'].clear(); plots['faults'].plot(np.arange(len(trends)),trends.warnings.to_numpy(),pen=pg.mkPen('#f5bb58',width=2),name='Warnings'); plots['faults'].plot(np.arange(len(trends)),trends.faults.to_numpy(),pen=pg.mkPen('#ff6374',width=2),name='Faults')
        temps=frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby('date').panel_temp.mean(); plots['temperature'].clear(); plots['temperature'].plot(np.arange(len(temps)),temps.to_numpy(),pen=pg.mkPen('#ef9f5b',width=2))
        daily_panel=frame.assign(date=pd.to_datetime(frame.timestamp).dt.date).groupby(['date','panel_id']).agg(energy=('energy_kwh','sum'),expected=('expected_power_kw',lambda s:float(s.sum())),faults=('fault_status','sum')).reset_index(); daily_panel['review']=((daily_panel.energy/np.maximum(daily_panel.expected,0.001))<.82)|(daily_panel.faults>=2); review=daily_panel.groupby('date').review.sum(); plots['maintenance'].clear(); plots['maintenance'].plot(np.arange(len(review)),review.to_numpy(),pen=pg.mkPen('#f5bb58',width=2),symbol='o',symbolSize=4)
        self.history_summary.setText(f"{self.historical_metadata['period_start']}–{self.historical_metadata['period_end']} • {len(frame):,} stored hourly panel readings • {selected_energy:,.2f} kWh for selected period • synthetic archive, read-only")
    def _refresh_historical_maintenance(self):
        if not hasattr(self,'maint_history_table'):return
        data=self.historical_summary.copy(); filt=self.maint_history_filter.currentText(); masks={'Normal Panels':data.condition.eq('NORMAL'),'Warning Panels':data.condition.eq('WARNING'),'Fault Panels':data.condition.eq('FAULT'),'Maintenance Required':data.maintenance_required}; data=data[masks[filt]] if filt in masks else data
        query=self.maint_history_search.text().strip().upper();
        if query:data=data[data.panel_id.str.contains(query,regex=False)]
        data=data.copy(); data['reason']=np.where(data.maintenance_required,data.maintenance_reason,'No maintenance threshold met'); data['maintenance_status']=np.where(data.maintenance_required,'Review required • derived from readings','No maintenance flagged')
        self._fill_table(self.maint_history_table,data,['panel_id','condition','energy_kwh','average_power_w','reason','maintenance_action','date_detected','maintenance_status'])
    def _refresh_historical_finance(self):
        if not hasattr(self,'hist_finance_values'):return
        metrics=historical_financial_summary(self.historical_df,self.hist_tariff_input.value(),self.hist_opex_input.value()); daily=metrics['daily_energy_kwh']; energy=metrics['energy_kwh']; tariff=metrics['tariff_per_kwh']; gross=metrics['gross_revenue']; operating=metrics['operating_expenses']; maintenance=metrics['maintenance_estimate']; lost_kwh=metrics['energy_loss_kwh']; profit=metrics['estimated_profit']
        values=[f'{energy:,.2f} kWh',f'{daily.mean():,.2f} kWh/day',f'₹{gross:,.2f}',f'₹{operating:,.2f}',f'₹{maintenance:,.2f}',f'{lost_kwh:,.2f} kWh',f'₹{profit:,.2f}']
        for label,value in zip(self.hist_finance_values,values):label.setText(value)
        self.hist_finance_energy_chart.clear(); self.hist_finance_energy_chart.plot(np.arange(len(daily)),daily.to_numpy(),pen=pg.mkPen('#53c9ee',width=2),symbol='o',symbolSize=4,name='Energy kWh'); self.hist_finance_chart.clear(); self.hist_finance_chart.setTitle(f'Estimated gross revenue by day • tariff ₹{tariff:,.2f}/kWh'); self.hist_finance_chart.plot(np.arange(len(daily)),daily.to_numpy()*tariff,pen=pg.mkPen('#69d8a6',width=2),symbol='o',symbolSize=4,name='Gross revenue ₹')
    def _energy_kwh(self,frame):
        if len(frame)<2:return 0.0
        d=frame[['timestamp','power_kw']].copy(); d['timestamp']=pd.to_datetime(d.timestamp,errors='coerce'); d=d.dropna().sort_values('timestamp')
        if d.empty:return 0.0
        interval=d.timestamp.shift(-1)-d.timestamp; typical=interval.dropna().dt.total_seconds().median()
        if pd.isna(typical) or typical<=0:typical=3600.0
        hours=interval.dt.total_seconds().fillna(typical).clip(lower=0,upper=max(typical*2,typical))/3600
        return float((d.power_kw.clip(lower=0)*hours).sum())
    def panel_detail(self,pid,historical=None,history_period=None):
        self.selected=pid; live=(self.array_mode.currentIndex()==0) if historical is None else not historical
        if live:
            selected=self.sim.readings[self.sim.readings.panel_id==pid]; r=selected.iloc[0]; expected=float(self.predictions(self.sim.readings)[int(pid[1:])-1]); start=pd.Timestamp(self.live_session_start)
            records=self.db.query('SELECT timestamp,power_kw FROM panel_readings WHERE panel_id=? AND timestamp>=? ORDER BY timestamp',(pid,start.isoformat(timespec='seconds')))
            day_records=records[pd.to_datetime(records.timestamp).dt.date==pd.Timestamp.now().date()] if not records.empty else records; month_records=records[pd.to_datetime(records.timestamp).dt.strftime('%Y-%m')==pd.Timestamp.now().strftime('%Y-%m')] if not records.empty else records
            day_energy=self._energy_kwh(day_records); month_energy=self._energy_kwh(month_records)
            history=self.db.query('SELECT timestamp,power_kw,fault_status,condition,panel_temp FROM panel_readings WHERE panel_id=? AND timestamp>=? ORDER BY timestamp',(pid,start.isoformat(timespec='seconds'))); view_label='LIVE'
            status='FAULT' if int(r.fault_status) else ('WARNING' if r.condition=='WARNING' else 'NORMAL'); faults=int(history.fault_status.sum()) if not history.empty else 0; warnings=int((history.condition=='WARNING').sum()) if not history.empty else 0
            maint=self.db.query('SELECT timestamp,status,recommendation,notes FROM maintenance_records WHERE panel_id=? ORDER BY timestamp DESC',(pid,)); maint_status='OPEN' if pid in self.open_work_orders else ('COMPLETED' if not maint.empty else 'No work orders')
            details=f"LIVE PANEL {pid}   |   Output {r.power_w:.1f} W   |   Voltage {r.voltage:.1f} V   |   Current {r.current:.2f} A   |   Efficiency {r.efficiency_pct:.1f}%\nExpected {expected*1000:.1f} W   |   Irradiance {r.irradiance:.0f} W/m²   |   Temperature {r.panel_temp:.1f} °C\nCondition {r.condition}   |   Daily energy {day_energy:.4f} kWh   |   Session month energy {month_energy:.2f} kWh\nLive history {warnings} warnings / {faults} faults   |   Maintenance {maint_status}"
            latest_maintenance='No live maintenance work orders on record.' if maint.empty else f"Latest live maintenance: {maint.iloc[0].status} • {maint.iloc[0].recommendation or maint.iloc[0].notes or 'No notes'}"
        else:
            month_history=self.historical_df[self.historical_df.panel_id==pid].copy()
            if historical is True and hasattr(self,'history_date'):
                selected_date='Full month' if history_period=='month' else self.history_date.currentText(); period_frame=self.historical_df if selected_date=='Full month' else self.historical_df[pd.to_datetime(self.historical_df.timestamp).dt.date.astype(str)==selected_date]
            else:
                selected_date=self.array_date.currentText(); period_frame=self.plant_history_data if self.plant_history_data is not None else self.historical_df
            history=period_frame[period_frame.panel_id==pid].copy(); selected=history.sort_values('timestamp').tail(1); r=selected.iloc[0]
            period_summary=summarize_panels(history,'day' if selected_date!='Full month' else 'month'); status=str(period_summary.iloc[0].condition); monthly_summary=self.historical_summary[self.historical_summary.panel_id==pid].iloc[0]
            expected=float(r.expected_power_kw); month_energy=float(month_history.energy_kwh.sum())
            if selected_date=='Full month':
                days=pd.to_datetime(history.timestamp).dt.date; final_day=max(days); day_energy=float(history.loc[days==final_day,'energy_kwh'].sum()); period_title=f"{self.historical_metadata['period_start']} to {self.historical_metadata['period_end']}"
            else: day_energy=float(history.energy_kwh.sum()); period_title=selected_date
            faults=int(history.fault_status.sum()); warnings=int((history.condition=='WARNING').sum()); maint_status='Review required (derived from readings)' if bool(monthly_summary.maintenance_required) else 'No maintenance threshold met'; view_label=f"HISTORICAL • {period_title}"
            details=(f"{view_label}  /  {pid}   •   STATUS {status}\nPOWER  latest {float(r.power_w):.1f} W  |  average {float(history.power_w.mean()):.1f} W  |  max {float(history.power_w.max()):.1f} W  |  min {float(history.power_w.min()):.1f} W\nEXPECTED POWER {expected*1000:.1f} W  •  ENERGY  day {day_energy:.3f} kWh  •  month {month_energy:.2f} kWh\nAVERAGE TEMP {history.panel_temp.mean():.1f} °C  •  VOLTAGE {history.voltage.mean():.1f} V  •  CURRENT {history.current.mean():.2f} A  •  EFFICIENCY {history.efficiency_pct.mean():.1f}%\nARCHIVE RECORDS  {len(history)} hours  •  {warnings} warning readings / {faults} fault readings  •  MAINTENANCE {maint_status}")
            latest_maintenance='No historical work-order log was available. The status above is a read-only assessment derived from archived readings.'
        dlg=QDialog(self); dlg.setWindowTitle(f'{pid} • {view_label} panel details'); dlg.resize(870,650); layout=QVBoxLayout(dlg)
        summary=QLabel(details)
        summary.setWordWrap(True); summary.setStyleSheet('background:#101f30;border:1px solid #29445d;border-radius:10px;padding:14px;color:#deedf8;font-size:12px;'); layout.addWidget(summary)
        plot_history=history.copy()
        if not plot_history.empty:
            plot_history['timestamp']=pd.to_datetime(plot_history.timestamp,errors='coerce'); plot_history=plot_history.dropna(subset=['timestamp']).sort_values('timestamp')
        power=pg.PlotWidget(title='Selected panel readings'); power.setBackground('#0d1724'); power.showGrid(x=True,y=True,alpha=.15)
        if not plot_history.empty: power.plot(np.arange(len(plot_history)),plot_history.power_kw.to_numpy(),pen=pg.mkPen('#59d9bd',width=2),name='Power kW')
        layout.addWidget(power,1)
        note=QLabel(latest_maintenance); note.setWordWrap(True); note.setStyleSheet('color:#a9bfd1;padding:6px'); layout.addWidget(note)
        close=QPushButton('Close'); close.clicked.connect(dlg.accept); layout.addWidget(close); dlg.exec()
    def complete_work_order(self):
        row=self.maint_table.currentRow()
        if row<0:return
        pid=self.maint_table.item(row,0).text()
        if pid not in self.open_work_orders:return
        with self.db.connect() as c:c.execute("UPDATE maintenance_records SET status='COMPLETED',notes=COALESCE(notes,'') || ' | completed by operator' WHERE panel_id=? AND status='OPEN'",(pid,))
        self.open_work_orders.discard(pid); self.sim.repaired_panels.add(int(pid[1:])); self.sim.readings=self.sim.step(); self.refresh_all()
    def fetch_weather(self):
        self.weather_badge.setText('WEATHER  •  updating')
        latitude=self.lat.value() if hasattr(self,'lat') else 28.6139; longitude=self.lon.value() if hasattr(self,'lon') else 77.209
        w=Worker(lambda:current_weather(latitude,longitude)); w.signals.done.connect(self.weather_done); w.signals.error.connect(self.weather_error); self.pool.start(w)
    def search_weather_city(self):
        name=self.weather_city.text().strip()
        if not name:return
        self.weather_badge.setText('WEATHER  •  locating')
        w=Worker(lambda:geocode_city(name)); w.signals.done.connect(self.city_done); w.signals.error.connect(self.weather_error); self.pool.start(w)
    def city_done(self,place):
        self.lat.setValue(place['latitude']); self.lon.setValue(place['longitude']); self.weather_place.setText(', '.join(x for x in [place['name'],place['admin1'],place['country']] if x)); self.fetch_weather()
    def weather_done(self,data):
        self.last_weather=f"LIVE OPEN-METEO • {condition(data['weather_code'])} • {data['temperature_2m']} °C"
        self.weather_temperature.setText(f"{data['temperature_2m']}°C")
        self.weather_condition.setText(f"{condition(data['weather_code'])}  •  Feels like {data['apparent_temperature']} °C")
        self.weather_icon.setText('☀' if data['weather_code']==0 else '⛅' if data['weather_code'] in (1,2,3) else '☁' if data['weather_code'] in (45,48) else '🌧' if data['weather_code'] in (51,53,55,61,63,65,80,81,82) else '⛈')
        self.weather_updated.setText(f"LIVE WEATHER  •  UPDATED {data['time']}  •  {data.get('_timezone','local time')}")
        self.weather_hero_stats[0].setText(f"Feels like\n{data['apparent_temperature']} °C")
        self.weather_hero_stats[1].setText(f"Humidity\n{data['relative_humidity_2m']} %")
        self.weather_hero_stats[2].setText(f"Wind speed\n{data['wind_speed_10m']} km/h")
        self.weather_hero_stats[3].setText(f"Precipitation\n{data['precipitation']} mm")
        hourly=data.get('_hourly',{}); daily=data.get('_daily',{})
        self.weather_extra[0].setText(f"{(daily.get('uv_index_max') or ['--'])[0]} max")
        self.weather_extra[1].setText((daily.get('sunrise') or ['--'])[0][-5:])
        self.weather_extra[2].setText((daily.get('sunset') or ['--'])[0][-5:])
        self.weather_extra[3].setText(f"{(hourly.get('precipitation_probability') or ['--'])[0]} %")
        for i,(day,low,high,code) in enumerate(zip(daily.get('time',[])[:7],daily.get('temperature_2m_min',[])[:7],daily.get('temperature_2m_max',[])[:7],daily.get('weather_code',[])[:7])):
            labels=self.forecast_cards[i]; labels[0].setText(pd.Timestamp(day).strftime('%a, %d')); labels[1].setText(f"{condition(code)}"); labels[2].setText(f"{high:.0f}° / {low:.0f}°")
        if hourly.get('time'):
            times=pd.to_datetime(hourly['time'][:24]); temps=hourly.get('temperature_2m',[])[:24]; self.weather_chart.clear(); self.weather_chart.plot(np.arange(len(temps)),temps,pen=pg.mkPen('#ffc95b',width=3),symbol='o',symbolSize=5,symbolBrush='#ffc95b')
            self.weather_chart.getAxis('bottom').setTicks([[(i,t.strftime('%H:%M')) for i,t in enumerate(times) if i%4==0]])
        self.weather_badge.setText(f"{data['temperature_2m']}°C  •  {condition(data['weather_code'])}")
        try:
            with self.db.connect() as c:c.execute('INSERT INTO weather_records VALUES(?,?)',(data['time'],json.dumps(data)))
        except Exception:pass
    def weather_error(self,error): self.last_weather='LIVE WEATHER UNAVAILABLE'; self.weather_badge.setText('WEATHER  •  unavailable'); self.weather_condition.setText('Could not reach Open-Meteo. Showing no synthetic weather as actual.') if hasattr(self,'weather_condition') else None
    def _run_ml_worker(self,fn,done):
        self.ml_progress.show(); self.ml_state_label.setText('Working in background…'); self.train_button.setEnabled(False); self.evaluate_button.setEnabled(False); self.compare_button.setEnabled(False)
        worker=Worker(fn); worker.signals.done.connect(done); worker.signals.error.connect(self.ml_error); self.pool.start(worker)
    def _load_saved_models(self):
        import joblib
        selected='enhanced_random_forest.joblib' if not self.metrics or self.metrics.get('best_model')=='FEWRF' else 'baseline_random_forest.joblib'
        return joblib.load(MODELS/selected),joblib.load(MODELS/'isolation_forest.joblib')
    def models_loaded(self,result):
        self._ml_job_done(); self.model,self.anomaly_model=result
        self.ml_state_label.setText('Trained models loaded • evaluation results available' if self.metrics else 'Trained models loaded • evaluate to populate test scores')
        if self.metrics:self.render_ml_results(self.metrics)
        self.refresh_all()
    def train(self):
        self._run_ml_worker(self._train_and_load,self.train_done)
    def _train_and_load(self):
        result=train_models(self.dataset,MODELS)
        import joblib
        model=joblib.load(MODELS/('enhanced_random_forest.joblib' if result['best_model']=='FEWRF' else 'baseline_random_forest.joblib'))
        anomaly=joblib.load(MODELS/'isolation_forest.joblib')
        return result,model,anomaly
    def evaluate(self):
        if self.model is None or not (MODELS/'baseline_random_forest.joblib').exists() or not (MODELS/'enhanced_random_forest.joblib').exists():
            self.ml_state_label.setText('Models unavailable • train models first'); return
        self._run_ml_worker(lambda:evaluate_models(self.dataset,MODELS),self.evaluation_done)
    def compare_models(self):
        if not self.metrics:
            self.evaluate(); return
        self._run_ml_worker(lambda:self._load_model_for(self.metrics['best_model']),self.comparison_done)
    def _load_model_for(self,best_model):
        import joblib
        name='enhanced_random_forest.joblib' if best_model=='FEWRF' else 'baseline_random_forest.joblib'
        return joblib.load(MODELS/name)
    def comparison_done(self,model):
        self._ml_job_done(); self.model=model
        self.ml_state_label.setText(f"Selected {self.metrics['best_model']} • lowest held-out RMSE")
        self.render_ml_results(self.metrics); self.refresh_all()
    def _ml_job_done(self):
        self.ml_progress.hide(); self.train_button.setEnabled(True); self.evaluate_button.setEnabled(True); self.compare_button.setEnabled(True)
    def train_done(self,loaded):
        self._ml_job_done(); result,self.model,self.anomaly_model=loaded; self.metrics=result; self.ml_state_label.setText(f"Training complete • best test model: {result['best_model']}")
        self.render_ml_results(result); self.refresh_all()
    def evaluation_done(self,result):
        self._ml_job_done(); self.metrics=result; self.ml_state_label.setText(f"Evaluation complete • best test model: {result['best_model']}"); self.render_ml_results(result); self.refresh_all()
    def render_ml_results(self,result):
        baseline=result['baseline']; enhanced=result['enhanced']
        self.rf_bars.setOpts(height=[baseline['MAE_kW'],baseline['RMSE_kW']])
        self.fewrf_bars.setOpts(height=[enhanced['MAE_kW'],enhanced['RMSE_kW']])
        self.ml_summary.setText(
            f"Dataset {result['dataset_rows']:,} rows / {result['panel_count']} panels • train {result['train_size']:,} • test {result['test_size']:,} • test begins {result['test_start_timestamp']}\n"
            f"Random Forest: MAE {baseline['MAE_kW']:.5f} kW • RMSE {baseline['RMSE_kW']:.5f} kW • R² {baseline['R2']:.5f} • train {result.get('baseline_training_seconds',0):.1f}s • inference {baseline['prediction_ms_per_panel']:.4f} ms/panel\n"
            f"FEWRF: MAE {enhanced['MAE_kW']:.5f} kW • RMSE {enhanced['RMSE_kW']:.5f} kW • R² {enhanced['R2']:.5f} • train {result.get('enhanced_training_seconds',0):.1f}s • inference {enhanced['prediction_ms_per_panel']:.4f} ms/panel\n"
            f"Best by held-out RMSE: {result['best_model']} • FEWRF tuning: {result.get('best_params')}"
        )
        self.pred_chart.setTitle(f"Chronological holdout • actual vs predicted (best model: {result['best_model']})")
        selected=result['enhanced'] if result['best_model']=='FEWRF' else result['baseline']
        self.pred_actual.setData(selected['actual_sample_kW'])
        self.predicted.setData(selected['predicted_sample_kW'])
        self.error_curve.setData(selected['error_sample_kW'])
    def ml_error(self,error):
        self._ml_job_done(); self.ml_state_label.setText('ML operation failed: '+error)
    def export_report(self,fmt):
        kind=self.report_kind.currentText(); slug=kind.lower().replace(' ','_'); name,filter_=QFileDialog.getSaveFileName(self,'Save report',str(REPORTS/f"{slug}.{fmt.lower()}"),'CSV (*.csv)' if fmt=='CSV' else 'PDF (*.pdf)')
        if not name:return
        if kind=='Daily generation': d=self.dataset.groupby(pd.to_datetime(self.dataset.timestamp).dt.date).agg(energy_kwh=('power_kw','sum'),avg_temp=('panel_temp','mean'),faults=('fault_status','sum')).reset_index(names='date')
        elif kind=='Panel performance': d=self.dataset.groupby('panel_id').agg(energy_kwh=('power_kw','sum'),average_power_kw=('power_kw','mean'),max_temperature_c=('panel_temp','max'),fault_observations=('fault_status','sum')).reset_index()
        elif kind=='Fault observations': d=self.dataset[self.dataset.fault_status==1][['timestamp','panel_id','power_kw','irradiance','panel_temp','condition']].copy()
        elif kind=='Maintenance assessment':
            d=self.sim.readings.copy(); d['predicted_kw']=self.predictions(d); d['performance_pct']=100*d.power_kw/np.maximum(d.predicted_kw,.01); d['maintenance_status']=np.where(d.performance_pct<80,'NEEDS INSPECTION',np.where(d.performance_pct<93,'MONITOR','GOOD')); d=d[['panel_id','power_kw','predicted_kw','performance_pct','panel_temp','maintenance_status']]
        elif kind=='Financial summary':
            kwh=self.total_generated_kwh; gross=kwh*self.tariff_input.value(); operating=kwh*self.opex_input.value(); d=pd.DataFrame([{'cumulative_generation_kwh':kwh,'tariff_per_kwh':self.tariff_input.value(),'gross_revenue_estimate':gross,'operating_cost_estimate':operating,'net_estimate':gross-operating-gross*.025}])
        else:
            d=pd.DataFrame([{'model':'Baseline Random Forest',**(self.metrics or {}).get('baseline',{})},{'model':'FEWRF',**(self.metrics or {}).get('enhanced',{})}])
        try:
            if fmt=='CSV':d.to_csv(name,index=False)
            else:
                from reportlab.lib import colors
                from reportlab.lib.pagesizes import letter,landscape
                from reportlab.platypus import SimpleDocTemplate,Table,TableStyle,Paragraph,Spacer
                from reportlab.lib.styles import getSampleStyleSheet
                doc=SimpleDocTemplate(name,pagesize=landscape(letter)); rows=[list(map(str,d.columns))]+[[str(v) for v in row] for row in d.itertuples(index=False,name=None)]; t=Table(rows,repeatRows=1); t.setStyle(TableStyle([('BACKGROUND',(0,0),(-1,0),colors.HexColor('#254831')),('TEXTCOLOR',(0,0),(-1,0),colors.white),('GRID',(0,0),(-1,-1),.3,colors.grey),('FONTSIZE',(0,0),(-1,-1),8)])); doc.build([Paragraph(f'Solar Power Plant Digital Twin • {kind} • synthetic demonstration data',getSampleStyleSheet()['Title']),Spacer(1,12),t])
            QMessageBox.information(self,'Report exported',name)
        except Exception as e:QMessageBox.critical(self,'Export failed',str(e))

if __name__=='__main__':
    app=QApplication(sys.argv); app.setStyle('Fusion'); win=MainWindow(); win.show(); sys.exit(app.exec())
