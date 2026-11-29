"""Isolated scheduler observation; synthetic provider, no paid calls or channels."""
import argparse
import asyncio
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select,func
from beta.db import Base,Job,Record,factory,put,uid
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_runtime import reception
from beta.domain import TripNeeds
from beta.memory import summarize
import beta.worker as scheduler


def observation_store(output, postgres_url=None):
    """Only a deliberately named local test DB; each run has its own schema."""
    if not postgres_url:
        engine,sessions=factory('sqlite:///'+str(output/'observation.db').replace('\\','/'))
        return engine,sessions,{'type':'SQLite','isolated':True}
    from sqlalchemy.engine import make_url
    from sqlalchemy.schema import CreateSchema
    url=make_url(postgres_url)
    if (url.drivername!='postgresql+psycopg' or url.host not in ('127.0.0.1','localhost')
        or url.database!='beta_observation' or url.query):
        raise ValueError('Observation requires local postgresql+psycopg beta_observation without URL options')
    schema='beta_observation_'+uuid4().hex
    admin,_=factory(url.render_as_string(hide_password=False))
    with admin.begin() as connection:connection.execute(CreateSchema(schema))
    scoped=url.update_query_dict({'options':'-csearch_path='+schema})
    engine,sessions=factory(scoped.render_as_string(hide_password=False))
    return engine,sessions,{'type':'PostgreSQL','database':url.database,'schema':schema,
                            'isolated':True,'retained_for_review':True}


class SyntheticProvider:
    def __init__(self,_):self.round=0
    async def stream(self,system,messages,*args):
        self.round+=1
        if system.startswith('将对话整理'):
            await asyncio.sleep(3)
            data=json.loads(messages[-1]['content'])
            events=data['recent_events']
            yield {'type':'text','text':json.dumps({'summary':'Synthetic scheduler observation only.',
                'event_ids':[events[-1]['id']]})}
        elif self.round==1:
            await asyncio.sleep(1.2)
            yield {'type':'tool','id':uid(),'name':'calculate_dates',
                'arguments':json.dumps({'start':'2027-01-01','end':'2027-01-03'})}
        else:
            assert json.loads(messages[-1]['content'])['days']==2
            yield {'type':'text','text':'Synthetic observation: two calendar days.'}


async def observe(seconds,output,postgres_url=None):
    import psutil
    output=output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    os.environ['PAID_MODELS_ENABLED']='false'
    engine,sessions,database=observation_store(output,postgres_url)
    Base.metadata.create_all(engine)
    with sessions() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('empty-observation'),{}))
        ids=[]
        for i in range(3):
            trip=put(db,'trip',TripNeeds(customer_id='synthetic-'+str(i)).model_dump(mode='json'))
            session=put(db,'session',{'trip_id':trip.id,'release_id':release.id,'mode':'sales'})
            ids.append(session.id)
        put(db,'message',{'role':'user','content':'Synthetic background summary source.'},owner=ids[2])
        db.commit()
    async def reception_fake(store,jid):await reception(store,jid,SyntheticProvider)
    async def dispatch(store,jid):
        with store() as db:kind=db.get(Job,jid).kind
        if kind=='summary':await summarize(store,jid,SyntheticProvider)
        else:await original_dispatch(store,jid)
    original_reception,original_dispatch=scheduler.reception,scheduler._run_job
    scheduler.reception,scheduler._run_job=reception_fake,dispatch
    stop=asyncio.Event();started=time.monotonic();deadline=started+seconds
    samples=[];latencies=[];errors=[];submitted=[];process=psutil.Process()
    process.cpu_percent()
    report={'synthetic_provider':True,'database':database,'seconds_requested':seconds,
        'source_commit':__import__('subprocess').check_output(['git','rev-parse','HEAD'],text=True).strip(),
        'complete':False,'pid':os.getpid(),'limitations':['Not real model quality or latency','Not public HTTP/SSE acceptance',
            *(['Not PostgreSQL concurrency'] if not postgres_url else ['Local isolated PostgreSQL, not target server resource acceptance'])]}
    def save():
        report.update(elapsed_seconds=time.monotonic()-started,samples=samples,latencies=latencies,errors=errors,submitted=len(submitted))
        temp=output/'report.tmp';temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');temp.replace(output/'report.json')
    async def customer(sid):
        turn=0
        while time.monotonic()<deadline:
            begin=time.monotonic()
            with sessions() as db:
                session=db.get(Record,sid);session.revision+=1
                message=put(db,'message',{'role':'user','content':'Synthetic date calculation, turn '+str(turn)},owner=sid)
                job=Job(kind='reception',owner=sid,dedup_key=uid(),payload={'revision':session.revision,'message_id':message.id})
                db.add(job);db.commit();jid=job.id;submitted.append(jid)
            while True:
                await asyncio.sleep(.2)
                with sessions() as db:
                    job=db.get(Job,jid)
                    if job.status in ('completed','failed','cancelled','interrupted'):
                        latencies.append({'kind':'reception','seconds':time.monotonic()-begin,'status':job.status})
                        if job.status!='completed':errors.append({'job':jid,'status':job.status,'error':job.error})
                        break
                if time.monotonic()-begin>25:raise RuntimeError('Interactive task did not terminate')
            turn+=1
            await asyncio.sleep(max(0,min(4-(time.monotonic()-begin),deadline-time.monotonic())))
    async def background():
        while time.monotonic()<deadline:
            with sessions() as db:
                session=db.get(Record,ids[2])
                job=Job(kind='summary',owner=session.id,dedup_key=uid(),payload={'revision':session.revision})
                db.add(job);db.commit();submitted.append(job.id)
            await asyncio.sleep(min(10,max(0,deadline-time.monotonic())))
    async def monitor():
        while not stop.is_set():
            with sessions() as db:
                counts=[{'kind':k,'status':s,'count':n} for k,s,n in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
            samples.append({'elapsed':time.monotonic()-started,'rss_bytes':process.memory_info().rss,
                'cpu_percent':process.cpu_percent(),'jobs':counts})
            save()
            try:await asyncio.wait_for(stop.wait(),timeout=1)
            except TimeoutError:pass
    worker=asyncio.create_task(scheduler.worker(sessions,stop));watch=asyncio.create_task(monitor())
    try:
        await asyncio.gather(background(),customer(ids[0]),customer(ids[1]))
        drain=time.monotonic()+30
        while True:
            with sessions() as db:
                pending=db.scalar(select(func.count()).select_from(Job).where(Job.status.in_(['queued','running'])))
            if not pending:break
            if time.monotonic()>drain:raise RuntimeError('Queue did not drain')
            await asyncio.sleep(.5)
        with sessions() as db:
            jobs=list(db.scalars(select(Job)))
            report['terminal_counts']={status:sum(j.status==status for j in jobs) for status in {j.status for j in jobs}}
            report['automatic_summary_jobs']=sum(j.id not in submitted and j.kind=='summary' for j in jobs)
            report['no_lost_tasks']=(set(submitted)<={j.id for j in jobs} and all(
                j.status=='completed' or (j.id not in submitted and j.kind=='summary' and j.status=='cancelled') for j in jobs))
            report['duplicate_replies']=any(db.scalar(select(func.count()).select_from(Record).where(Record.owner==sid,Record.kind=='message')) != 2*sum(j.owner==sid and j.kind=='reception' for j in jobs) for sid in ids[:2])
        running=[{j['kind']:j['count'] for j in sample['jobs'] if j['status']=='running'} for sample in samples]
        report['max_running_reception']=max((r.get('reception',0) for r in running),default=0)
        report['max_running_background']=max((r.get('summary',0) for r in running),default=0)
        report['observed_two_plus_background']=any(r.get('reception')==2 and r.get('summary')==1 for r in running)
        report['peak_rss_bytes']=max((s['rss_bytes'] for s in samples),default=0)
        values=sorted(v['seconds'] for v in latencies)
        report['synthetic_latency_seconds']={str(p):values[min(len(values)-1,int((len(values)-1)*p/100))] for p in (50,95,99)} if values else {}
        report['complete']=True
        report['passed']=(report['no_lost_tasks'] and not report['duplicate_replies'] and not errors
                          and report['max_running_reception']<=2 and report['max_running_background']<=1
                          and report['observed_two_plus_background'])
    finally:
        stop.set();await asyncio.wait_for(worker,30);await watch
        scheduler.reception,scheduler._run_job=original_reception,original_dispatch
        save();engine.dispose()
    print(json.dumps({k:v for k,v in report.items() if k not in ('samples','latencies')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=1800);parser.add_argument('--output',type=Path)
    parser.add_argument('--postgres-url-env',help='Environment variable containing a local isolated beta_observation PostgreSQL URL')
    args=parser.parse_args()
    if args.seconds<10:parser.error('At least 10 seconds required')
    postgres_url=os.environ.get(args.postgres_url_env) if args.postgres_url_env else None
    if args.postgres_url_env and not postgres_url:parser.error('Named PostgreSQL URL variable is empty')
    asyncio.run(observe(args.seconds,args.output or Path('private')/('scheduler-observation-'+uuid4().hex),postgres_url))
