import sqlite3
from pathlib import Path
import pandas as pd

class PlantDB:
    def __init__(self,path):
        self.path=Path(path); self.path.parent.mkdir(parents=True,exist_ok=True); self.init()
    def connect(self): return sqlite3.connect(self.path)
    def init(self):
        with self.connect() as c:
            c.executescript('''CREATE TABLE IF NOT EXISTS panel_readings(timestamp TEXT,panel_id TEXT,irradiance REAL,panel_temp REAL,ambient_temp REAL,humidity REAL,wind_speed REAL,cloud_cover REAL,voltage REAL,current REAL,power_kw REAL,power_w REAL,efficiency_pct REAL,fault_status INTEGER,condition TEXT);
            CREATE TABLE IF NOT EXISTS historical_generation(timestamp TEXT,panel_id TEXT,power_kw REAL,PRIMARY KEY(timestamp,panel_id));
            CREATE TABLE IF NOT EXISTS fault_records(id INTEGER PRIMARY KEY AUTOINCREMENT,timestamp TEXT,panel_id TEXT,category TEXT,severity TEXT,actual_kw REAL,expected_kw REAL,deviation REAL,recommendation TEXT);
            CREATE TABLE IF NOT EXISTS maintenance_records(id INTEGER PRIMARY KEY AUTOINCREMENT,timestamp TEXT,panel_id TEXT,status TEXT,recommendation TEXT,notes TEXT);
            CREATE TABLE IF NOT EXISTS prediction_records(timestamp TEXT,panel_id TEXT,actual_kw REAL,predicted_kw REAL);
            CREATE TABLE IF NOT EXISTS weather_records(timestamp TEXT,payload TEXT);
            CREATE TABLE IF NOT EXISTS simulation_settings(key TEXT PRIMARY KEY,value TEXT);
            CREATE TABLE IF NOT EXISTS financial_records(timestamp TEXT,tariff REAL,opex REAL,maintenance_cost REAL);''')
            cols={row[1] for row in c.execute('PRAGMA table_info(panel_readings)')}
            for name in ('power_w','efficiency_pct'):
                if name not in cols:c.execute(f'ALTER TABLE panel_readings ADD COLUMN {name} REAL')
    def import_history(self,df):
        with self.connect() as c:
            count=c.execute('SELECT COUNT(*) FROM historical_generation').fetchone()[0]
            if count!=len(df):
                c.execute('DELETE FROM historical_generation'); c.execute('DELETE FROM panel_readings')
                df[['timestamp','panel_id','power_kw']].to_sql('historical_generation',c,index=False,if_exists='append')
                df[['timestamp','panel_id','irradiance','panel_temp','ambient_temp','humidity','wind_speed','cloud_cover','voltage','current','power_kw','power_w','efficiency_pct','fault_status','condition']].to_sql('panel_readings',c,index=False,if_exists='append')
    def append_live(self,df):
        with self.connect() as c: df[['timestamp','panel_id','irradiance','panel_temp','ambient_temp','humidity','wind_speed','cloud_cover','voltage','current','power_kw','power_w','efficiency_pct','fault_status','condition']].to_sql('panel_readings',c,index=False,if_exists='append')
    def query(self,sql,params=()):
        with self.connect() as c: return pd.read_sql_query(sql,c,params=params)
    def get_setting(self,key,default=None):
        with self.connect() as c:
            row=c.execute('SELECT value FROM simulation_settings WHERE key=?',(key,)).fetchone()
        return row[0] if row else default
    def set_setting(self,key,value):
        with self.connect() as c:
            c.execute('INSERT INTO simulation_settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value',(key,str(value)))
