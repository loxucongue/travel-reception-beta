"""Isolated, no-model browser fixture for source-bound quotation cards."""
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
from beta.business_clock import frozen_business_time
from scripts.lifecycle_catalog import lifecycle_catalog

ROOT=Path(__file__).resolve().parents[1]
url='sqlite:///'+str(ROOT/'private'/('quote-ui-'+uuid4().hex+'.db')).replace('\\','/')
os.environ.update(COOKIE_SECURE='false',PUBLIC_ORIGIN='http://127.0.0.1:8036',
    BETA_BLOB_ROOT=str(ROOT/'private/material-blobs'),MODEL_PROFILES='{}')
os.environ.pop('PAID_MODELS_ENABLED',None)
engine,sessions=factory(url);Base.metadata.create_all(engine)
graph,_=lifecycle_catalog()
snapshot=compile_catalog_release(default_configuration('quotation-fixture'),graph.model_dump(mode='json'),trial=True)
with sessions() as db, frozen_business_time('2026-12-06T12:00:00+08:00'):
    actor=put(db,'user',{'role':'admin','password':password_hash('local-browser-only')},owner='ui-quote')
    put(db,'catalog',graph.model_dump(mode='json'),id='fixture',owner=actor.id)
    release=put(db,'release',snapshot,id='quote-fixture',owner=actor.id)
    for name,language,party,children in [('adult-zh','zh',3,0),('family-zh','zh',3,1),
            ('conditional-en','en',None,0),('family-en','en',3,1),('reference-en','en',3,0),
            ('supplement-zh','zh',1,0),('supplement-en','en',1,0)]:
        trip=put(db,'trip',TripNeeds(customer_id='synthetic').model_dump(mode='json'),owner=actor.id)
        session=put(db,'session',{'mode':'sales','release_id':release.id,'trip_id':trip.id},owner=actor.id,id='quote-'+name)
        source=put(db,'message',{'role':'user','content':f'Synthetic party: adults={None if party is None else party-children}, children={children}. '+name},owner=session.id)
        executor=CatalogExecutor(db,session,snapshot,session.revision)
        executor.execute('update_trip',{'field':'composition','party_composition':{'adults':None if party is None else party-children,'children':children},
            'state':'known','source_id':source.id,'quote':source.payload['content']},'party-'+name)
        query={'product_id':'beijing_micro_5d','children':children,'group_type':'private'}
        if name.startswith('supplement-'):
            query={'product_id':'peach_11d_2027','departure':'2027-03-20','group_type':'shared',
                'supplements':[{'term_id':'peach_11d_2027.single-occupancy','quantity':1}]}
        if name=='reference-en':query['query_scope']='reference'
        if party is not None:query['party_size']=party
        quoted=executor.execute('quote',query,'source-'+name)
        shown=executor.execute('present',{'kind':'quote','ids':[query['product_id']],
            'quote_source_id':quoted['quote_record_id'],'display_language':language},'display-'+name)
        assert shown['status']=='success',shown
        put(db,'message',{'role':'assistant','content':'Synthetic UI check only; no customer message, model call or booking.'},owner=session.id)
    module_id=next(e.id for e in graph.entities if e.kind=='module' and e.status=='approved')
    for name,days,scope in [('whole',10,'whole_trip'),('local',10,'local_itinerary'),('range',{'min':None,'max':10},'whole_trip')]:
        trip=put(db,'trip',TripNeeds(customer_id='synthetic-duration').model_dump(mode='json'),owner=actor.id)
        session=put(db,'session',{'mode':'sales','release_id':release.id,'trip_id':trip.id},owner=actor.id,id='duration-'+name)
        source=put(db,'message',{'role':'user','content':f'Synthetic UI duration {days}, scope {scope}; no real customer.'},owner=session.id)
        executor=CatalogExecutor(db,session,snapshot,session.revision)
        executor.execute('update_trip',{'field':'duration','duration_details':{'days':days,'scope':scope},
            'state':'known','source_id':source.id,'quote':source.payload['content']},'duration-source-'+name)
        plan=executor.execute('revise_plan',{'operation':'create','module_ids':[module_id],
            'bind_needs':[{'field':'duration'}]},'duration-plan-'+name)['plan']
        executor.execute('check_plan',{'plan_id':plan['id'],'holiday_days':10},'duration-check-'+name)
    db.commit()
app=FastAPI()
core=create_app(url)
core.mount('/',StaticFiles(directory=ROOT/'frontend/dist',html=True))
app.mount('/__reception_beta',core)
