"""Local browser fixture using actual source-backed cards, without model access."""
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base,factory,put
from beta.domain import TripNeeds
from beta.catalog_release import default_configuration,compile_catalog_release
from beta.catalog_execution import CatalogExecutor
from scripts.lifecycle_catalog import lifecycle_catalog

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+str(ROOT/'private'/('selected-material-ui-'+uuid4().hex+'.db')).replace('\\','/')
os.environ.update(COOKIE_SECURE='false',PUBLIC_ORIGIN='http://127.0.0.1:8027',
    PAID_MODELS_ENABLED='false',MODEL_PROFILES='{}',BETA_BLOB_ROOT=str(ROOT/'private/material-blobs'))
engine,sessions=factory(url);Base.metadata.create_all(engine)
graph,_=lifecycle_catalog();snapshot=compile_catalog_release(default_configuration('ui-selected-media'),graph,trial=True)
with sessions() as db:
    put(db,'user',{'role':'reviewer','password':password_hash('local-browser-only')},owner='ui-media')
    release=put(db,'release',snapshot)
    trip=put(db,'trip',TripNeeds(customer_id='synthetic-browser-fixture').model_dump(mode='json'))
    session=put(db,'session',{'release_id':release.id,'mode':'sales','trip_id':trip.id},id='selected-media-session')
    for n,(question,args) in enumerate([
        ('只比较住宿，不要图片',{'ids':['peach_9d_2027','peach_11d_2027'],'kind':'comparison','dimensions':['hotel']}),
        ('只看绒布房间和卫生间照片',{'ids':['peach_11d_2027'],'kind':'recommendation',
            'material_ids':['routes12-rongbuk-room','rongbuk-bathroom-20261016']}),
        ('现在看完整十一日介绍',{'ids':['peach_11d_2027'],'kind':'introduction'})]):
        put(db,'message',{'role':'user','content':question},owner=session.id)
        result=CatalogExecutor(db,session,snapshot,session.revision).execute('present',args,'ui-present-'+str(n))
        if result['status']!='success':raise ValueError('Fixture material selection failed')
    db.commit()
app=FastAPI();core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True));app.mount('/__reception_beta',core)
