"""Local-only v2 timing-state browser fixture; no provider, worker or live data."""
import os
from pathlib import Path
from uuid import uuid4
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base, factory, put
from beta.domain import TripNeeds
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_execution import CatalogExecutor
from scripts.lifecycle_catalog import lifecycle_catalog

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+(ROOT/'private'/('timing-ui-'+uuid4().hex+'.db')).as_posix()
os.environ.update(COOKIE_SECURE='false',PUBLIC_ORIGIN='http://127.0.0.1:8037',MODEL_PROFILES='{}')
os.environ.pop('PAID_MODELS_ENABLED',None)
engine,sessions=factory(url);Base.metadata.create_all(engine)
graph,_=lifecycle_catalog()
snapshot=compile_catalog_release(default_configuration('timing-ui'),graph.model_dump(mode='json'),trial=True)
with sessions() as db:
    actor=put(db,'user',{'role':'admin','password':password_hash('local-browser-only')},owner='ui-timing')
    release=put(db,'release',snapshot,id='timing-fixture',owner=actor.id)
    module=next(e.id for e in graph.entities if e.kind=='module' and e.status=='approved')
    trip=put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'),owner=actor.id)
    session=put(db,'session',{'mode':'sales','release_id':release.id,'trip_id':trip.id},id='timing-review',owner=actor.id)
    initial=put(db,'message',{'role':'user','content':'界面演练：2027年1月6日抵达北京，最晚1月13日离开西藏。'},owner=session.id)
    executor=CatalogExecutor(db,session,snapshot,session.revision)
    for topic,meaning,place,relation,day in [('beijing_arrival','arrival','北京','alternatives',6),('tibet_departure','departure','西藏','not_after',13)]:
        executor.execute('update_trip',{'field':'dates','topic':topic,'state':'known','source_id':initial.id,'quote':initial.payload['content'],
            'date_choices':{'meaning':meaning,'place':place,'relation':relation,'alternatives':[{'year':2027,'month':1,'day':day}]}},'initial-'+topic)
    plan=executor.execute('revise_plan',{'operation':'create','module_ids':[module],
        'bind_needs':[{'field':'dates','topic':'beijing_arrival'},{'field':'dates','topic':'tibet_departure'}]},'create-timing-plan')['plan']
    correction=put(db,'message',{'role':'user','content':'界面演练：改为最晚1月14日离开西藏，北京抵达时间不变。'},owner=session.id)
    executor.execute('update_trip',{'field':'dates','topic':'tibet_departure','state':'known','source_id':correction.id,'quote':correction.payload['content'],
        'date_choices':{'meaning':'departure','place':'西藏','relation':'not_after','alternatives':[{'year':2027,'month':1,'day':14}]}},'correct-tibet')
    executor.execute('check_plan',{'plan_id':plan['id']},'check-timing-plan')
    put(db,'message',{'role':'assistant','content':'隔离界面演练：北京抵达日期不变，西藏离开期限已更正。此页面没有调用模型或发送客户消息。'},owner=session.id)
    db.commit()
app=FastAPI()
core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
