"""Local-only browser fixture: source images, synthetic conversation, no model."""
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base,factory,put
from beta.domain import TripNeeds
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_execution import CatalogExecutor
from scripts.lifecycle_catalog import lifecycle_catalog

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+str(ROOT/'private'/('lifecycle-ui-'+uuid4().hex+'.db')).replace('\\','/')
os.environ['COOKIE_SECURE']='false'
os.environ['PUBLIC_ORIGIN']='http://127.0.0.1:8025'
os.environ['BETA_BLOB_ROOT']=str(ROOT/'private/material-blobs')
os.environ.pop('PAID_MODELS_ENABLED',None)
os.environ['MODEL_PROFILES']='{}'
engine,sessions=factory(url);Base.metadata.create_all(engine)
graph,_=lifecycle_catalog()
snapshot=compile_catalog_release(default_configuration('fixture'),graph.model_dump(mode='json'),trial=True)
with sessions() as db:
    actor=put(db,'user',{'role':'admin','password':password_hash('local-browser-only')},owner='ui-lifecycle')
    put(db,'catalog',graph.model_dump(mode='json'),id='fixture',owner=actor.id)
    release=put(db,'release',snapshot,id='source-material-fixture',owner=actor.id)
    for route in (e for e in graph.entities if e.kind=='route'):
        trip=put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'),owner=actor.id)
        session=put(db,'session',{'mode':'sales','release_id':release.id,'trip_id':trip.id},owner=actor.id,id='preview-'+route.id)
        put(db,'message',{'role':'user','content':'隔离页面验收：展示本线路介绍。'},owner=session.id)
        CatalogExecutor(db,session,snapshot,session.revision).execute('present',{
            'kind':'introduction','ids':[route.id],'reasons':{},'introduction_limit':50},'preview-tool-'+route.id)
        put(db,'message',{'role':'assistant','content':'本页为合成演练，仅验证原有素材和图文顺序，不代表真实客户发送或业务事实验收。'},owner=session.id)
    db.commit()
app=FastAPI()
core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
