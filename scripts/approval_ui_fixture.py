"""Disposable no-model browser fixture, served only on localhost."""
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base,factory,put
ROOT=Path(__file__).resolve().parents[1]
target=ROOT/'private'/('approval-ui-'+uuid4().hex+'.db')
url='sqlite:///'+str(target).replace('\\','/')
os.environ['COOKIE_SECURE']='false'
os.environ['PUBLIC_ORIGIN']='http://127.0.0.1:8024'
os.environ.pop('PAID_MODELS_ENABLED',None)
os.environ['MODEL_PROFILES']='{}'
engine,sessions=factory(url);Base.metadata.create_all(engine)
with sessions() as db:
    put(db,'user',{'role':'reviewer','password':password_hash('local-browser-only')},owner='ui-approval')
    put(db,'evaluation',{'title':'隔离审核验收 · 合成数据','cases':[{'case_id':'synthetic','repeat':0,
        'failure':None,'dialogue':[{'input':'Test question','output':'Synthetic answer'}],
        'model_assessment':{'acceptable':True,'critical_failure':False}}],
        'complete_suite':True,'held_out_completed':True,'acceptance_rate':1,'critical_failures':0,
        'eligible':False,'digest':'synthetic-not-a-release'},id='approval-browser-fixture')
    db.commit()
app=FastAPI()
core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
