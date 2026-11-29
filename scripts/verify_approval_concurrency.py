"""Exercise real PostgreSQL row locks with two authenticated API requests.
Only an isolated local cluster and a new schema are accepted; no paid models.
"""
import concurrent.futures
import json
import os
from pathlib import Path
import threading
import time
from uuid import uuid4
from sqlalchemy import create_engine, event, select, text
from sqlalchemy.engine import make_url
from fastapi.testclient import TestClient
from beta.api import create_app
from beta.auth import password_hash
from beta.db import Base, Record, factory, put


def main():
    url=make_url(Path('private/postgres-observation-20261129/connection').read_text().strip())
    if url.host!='127.0.0.1' or url.port!=55439 or url.database!='beta_observation':
        raise ValueError('Unexpected database fingerprint')
    observer=create_engine(url)
    schema='approval_probe_'+uuid4().hex
    with observer.begin() as conn:
        conn.execute(text('CREATE SCHEMA '+schema))
    scoped=url.update_query_dict({'options':'-c search_path='+schema,'application_name':schema})
    wire=scoped.render_as_string(hide_password=False)
    engine,sessions=factory(wire)
    Base.metadata.create_all(engine)
    os.environ['COOKIE_SECURE']='false';os.environ['PUBLIC_ORIGIN']='http://testserver'
    os.environ.pop('PAID_MODELS_ENABLED',None)
    with sessions() as db:
        put(db,'user',{'role':'reviewer','password':password_hash('local-probe-only')},owner='reviewer')
        db.commit()
    app=create_app(wire)
    def client():
        c=TestClient(app,headers={'origin':'http://testserver'})
        assert c.post('/api/login',json={'username':'reviewer','password':'local-probe-only'}).status_code==200
        return c
    rows=[]
    try:
        for first in ('review','approve'):
            with sessions() as db:
                r=put(db,'evaluation',{'cases':[{'case_id':'case','repeat':0,'failure':None,
                    'dialogue':[{'input':'Question','output':'Answer'}],
                    'model_assessment':{'acceptable':True,'critical_failure':False}}],
                    'complete_suite':True,'held_out_completed':True,'acceptance_rate':1,
                    'critical_failures':0,'eligible':False,'digest':'synthetic-release'})
                db.commit();rid=r.id;revision=r.revision
            held=threading.Event();release=threading.Event()
            c1,c2=client(),client()
            def request(c,action):
                path=f'/api/evaluations/{rid}/'
                if action=='review':
                    return c.post(path+'cases/review',json={'revision':revision,'case_id':'case','repeat':0,
                        'acceptable':False,'critical_failure':True,'reason':'Source evidence does not support this product promise.'})
                return c.post(path+'approve',json={'revision':revision})
            # FastAPI runs synchronous endpoints on its own worker threads, so
            # mark the transaction using an API engine connection rather than caller names.
            def gate(conn,cursor,statement,parameters,context,executemany):
                if statement.startswith('UPDATE records') and not held.is_set():
                    held.set()
                    if not release.wait(15): raise TimeoutError('Test did not release transaction')
            event.listen(engine,'before_cursor_execute',gate)
            try:
                with concurrent.futures.ThreadPoolExecutor(max_workers=2) as pool:
                    a=pool.submit(request,c1,first)
                    assert held.wait(5),'First API transaction never reached locked update'
                    b=pool.submit(request,c2,'approve' if first=='review' else 'review')
                    blocked=False;deadline=time.monotonic()+8
                    while time.monotonic()<deadline:
                        with observer.connect() as conn:
                            blocked=bool(conn.scalar(text("SELECT count(*) FROM pg_stat_activity WHERE application_name=:app AND wait_event_type='Lock'"),{'app':schema}))
                        if blocked:break
                        time.sleep(.05)
                    release.set()
                    ra,rb=a.result(timeout=10),b.result(timeout=10)
                    assert blocked,'No real PostgreSQL lock wait was observed'
                    assert ra.status_code==200,(ra.status_code,ra.text)
                    assert rb.status_code==409,(rb.status_code,rb.text)
                with sessions() as db:
                    result=db.get(Record,rid)
                    audits=[r.payload for r in db.scalars(select(Record).where(Record.kind=='audit')) if r.payload.get('target')==rid]
                    assert result.revision==revision+1
                    assert bool(result.payload.get('eligible'))==(first=='approve')
                    assert len(audits)==int(first=='approve')
                    rows.append({'first':first,'lock_wait_observed':blocked,'statuses':[ra.status_code,rb.status_code],
                        'final_revision':result.revision,'eligible':result.payload.get('eligible'),
                        'approval_audits':len(audits)})
            finally:
                release.set();event.remove(engine,'before_cursor_execute',gate);c1.close();c2.close()
        report={'database':'isolated local PostgreSQL 16','schema':schema,'cases':rows,
            'real_model_calls':0,'production_touched':False,'public_deployment':False}
        Path('docs/tibet-stage1/evaluation-approval-postgres.json').write_text(json.dumps(report,indent=2)+'\n',encoding='utf8')
        print(json.dumps(report))
    finally:
        engine.dispose();observer.dispose()

if __name__=='__main__':main()
