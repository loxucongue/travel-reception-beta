"""Isolated browser exercise with actual quotation tools and no model calls."""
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
from beta.catalog_actions import read_call
from beta.business_clock import frozen_business_time
from scripts.lifecycle_catalog import lifecycle_catalog

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+str(ROOT/'private'/('conditional-fare-ui-'+uuid4().hex+'.db')).replace('\\','/')
os.environ.update(COOKIE_SECURE='false',PUBLIC_ORIGIN='http://127.0.0.1:8026',PAID_MODELS_ENABLED='false',MODEL_PROFILES='{}')
engine,sessions=factory(url);Base.metadata.create_all(engine)
graph,_=lifecycle_catalog();snapshot=compile_catalog_release(default_configuration('ui-fare'),graph,trial=True)
with sessions() as db, frozen_business_time('2026-12-05T12:00:00+08:00'):
    put(db,'user',{'role':'reviewer','password':password_hash('local-browser-only')},owner='ui-fare')
    release=put(db,'release',snapshot)
    trip=put(db,'trip',TripNeeds(customer_id='fixture').model_dump(mode='json'))
    session=put(db,'session',{'release_id':release.id,'mode':'sales','trip_id':trip.id},id='fare-ui-session')
    for text,count,group in [('先看看价格，人数未定',None,'shared'),('五人拼团，儿童情况未确认',5,'shared'),('改成五人自己一团',5,'private')]:
        put(db,'message',{'role':'user','content':text},owner=session.id)
        args={'product_id':'tibet_overview_10d','party_size':count,'group_type':group,
              'departure_window':{'start':'2027-07-01','end':'2027-07-31'}}
        result=read_call(snapshot,'quote',args,mode='sales')
        put(db,'tool',{'name':'quote','arguments':args,'result':result,'release_digest':snapshot['digest']},owner=session.id)
    db.commit()
app=FastAPI();core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True));app.mount('/__reception_beta',core)
