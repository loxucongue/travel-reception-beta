"""Isolated scheduler observation; synthetic provider, no paid calls or channels."""
import argparse
import asyncio
from datetime import timezone
import json
import os
from pathlib import Path
import sys
import time
from uuid import uuid4

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select,func
from beta.db import Base,Job,Record,factory,put,uid,now
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_runtime import reception
from beta.domain import TripNeeds
from beta.memory import summarize
import beta.worker as scheduler


def write_observation_report(output, report):
    """Windows readers can briefly hold the destination; never discard a sample."""
    temp=output/'report.tmp'
    temp.write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    for attempt in range(6):
        try:
            temp.replace(output/'report.json')
            return
        except PermissionError:
            if attempt==5:raise
            time.sleep(.05)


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
            return
        wire=next(m['content'] for m in reversed(messages) if m['role']=='user')
        assert wire.startswith('[event_id=')
        request=json.loads(wire.split('] ',1)[1])
        route=request['route'];turn=request['turn']
        if self.round==1:
            await asyncio.sleep(1.2)
            calls=[('read_catalog',{'ids':[route],'dimensions':['hotel','shopping']}),
                   ('compare_options',{'ids':['peach_11d_2027','peach_9d_2027'],'dimensions':['hotel']}),
                   ('quote',{'product_id':route,'departure':'2027-03-21','party_size':2,'children':0,'group_type':'shared'})]
            for name,args in calls:yield {'type':'tool','id':uid(),'name':name,'arguments':json.dumps(args)}
        elif self.round==2 and turn==0:
            yield {'type':'tool','id':uid(),'name':'present',
                'arguments':json.dumps({'kind':'introduction','ids':[route]})}
        else:
            # Inspect actual returned tools, not just whether the job ended.
            current=[]
            for m in reversed(messages):
                if m['role']=='user':break
                if m['role']=='tool':
                    value=json.loads(m['content'])
                    current.append(value['data'] if 'evidence_by_ref' in value else value)
            assert current and all(r.get('status')=='success' for r in current), 'Synthetic probe tool failed'
            yield {'type':'text','text':'Synthetic catalogue observation only; not an evaluated customer answer.'}


async def observe(seconds,output,postgres_url=None):
    import psutil
    output=output.resolve()
    output.mkdir(parents=True,exist_ok=False)
    os.environ['PAID_MODELS_ENABLED']='false'
    engine,sessions,database=observation_store(output,postgres_url)
    Base.metadata.create_all(engine)
    with sessions() as db:
        from scripts.lifecycle_catalog import lifecycle_catalog
        graph,_=lifecycle_catalog()
        release=put(db,'release',compile_catalog_release(default_configuration('catalogue-observation'),graph,trial=True))
        release_digest=release.payload['digest']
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
        'release_digest':release_digest,'workload':'Two long sessions: actual catalogue read, comparison, quote, first-turn introduction; background summaries',
        'source_files':{str(p):__import__('hashlib').sha256(p.read_bytes()).hexdigest()
            for p in [*sorted(Path('beta').glob('*.py')),Path(__file__)]},
        'complete':False,'pid':os.getpid(),'limitations':['Not real model quality or latency','Not public HTTP/SSE acceptance',
            *(['Not PostgreSQL concurrency'] if not postgres_url else ['Local isolated PostgreSQL, not target server resource acceptance'])]}
    def save():
        report.update(elapsed_seconds=time.monotonic()-started,samples=samples,latencies=latencies,errors=errors,submitted=len(submitted))
        write_observation_report(output,report)
    async def customer(sid,route):
        turn=0
        while time.monotonic()<deadline:
            begin=time.monotonic()
            with sessions() as db:
                session=db.get(Record,sid);session.revision+=1
                message=put(db,'message',{'role':'user','content':json.dumps({'probe':'synthetic','turn':turn,'route':route})},owner=sid)
                job=Job(kind='reception',owner=sid,dedup_key=uid(),payload={'revision':session.revision,'message_id':message.id})
                db.add(job);db.commit();jid=job.id;submitted.append(jid)
            while True:
                await asyncio.sleep(.2)
                with sessions() as db:
                    job=db.get(Job,jid)
                    if job.status in ('completed','failed','cancelled','interrupted'):
                        latencies.append({'kind':'reception','seconds':time.monotonic()-begin,'status':job.status,
                            'first_effective_seconds':job.result.get('first_effective_seconds'),
                            'first_visible_seconds':job.result.get('first_visible_seconds'),
                            'first_tool_result_seconds':job.result.get('first_tool_result_seconds'),
                            'tool_calls':job.result.get('tool_calls'),'rounds':job.result.get('rounds')})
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
        await asyncio.gather(background(),customer(ids[0],'peach_11d_2027'),customer(ids[1],'peach_9d_2027'))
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
                j.status in ('completed','failed','cancelled','interrupted') for j in jobs))
            report['expected_terminal_states']=all(j.status=='completed' or
                (j.id not in submitted and j.kind=='summary' and j.status=='cancelled') for j in jobs)
            replies=list(db.scalars(select(Record).where(Record.owner.in_(ids[:2]),Record.kind=='message')))
            counts={j.id:sum(r.payload.get('role')=='assistant' and r.payload.get('job_id')==j.id for r in replies)
                    for j in jobs if j.kind=='reception'}
            report['duplicate_replies']=any(n>1 for n in counts.values())
            report['completed_without_reply']=[j.id for j in jobs if j.kind=='reception' and j.status=='completed' and counts[j.id]==0]
            presentations=list(db.scalars(select(Record).where(Record.owner.in_(ids[:2]),Record.kind=='presentation')))
            report['introduction_count']=len(presentations)
            report['introductions_complete_once_per_session']=(len(presentations)==2 and
                {p.owner for p in presentations}==set(ids[:2]) and all(p.payload.get('complete') for p in presentations))
        running=[{j['kind']:j['count'] for j in sample['jobs'] if j['status']=='running'} for sample in samples]
        report['max_running_reception']=max((r.get('reception',0) for r in running),default=0)
        report['max_running_background']=max((r.get('summary',0) for r in running),default=0)
        report['observed_two_plus_background']=any(r.get('reception')==2 and r.get('summary')==1 for r in running)
        report['peak_rss_bytes']=max((s['rss_bytes'] for s in samples),default=0)
        report['peak_queued']=max((sum(j['count'] for j in s['jobs'] if j['status']=='queued') for s in samples),default=0)
        values=sorted(v['seconds'] for v in latencies)
        report['synthetic_latency_seconds']={str(p):values[min(len(values)-1,int((len(values)-1)*p/100))] for p in (50,95,99)} if values else {}
        report['complete']=True
        report['passed']=(report['no_lost_tasks'] and report['expected_terminal_states'] and not report['duplicate_replies']
                          and not report['completed_without_reply'] and report['introductions_complete_once_per_session'] and not errors
                          and report['max_running_reception']<=2 and report['max_running_background']<=1
                          and report['observed_two_plus_background'])
    except Exception as error:
        errors.append({'stage':'workload_or_drain','error':type(error).__name__+': '+str(error)})
        report['passed']=False;report['complete']=False
        with sessions() as db:
            report['pending_at_failure']=[{'id':j.id,'kind':j.kind,'status':j.status,
                'age_seconds':max(0,(now()-j.created_at.replace(tzinfo=timezone.utc)).total_seconds())}
                for j in db.scalars(select(Job).where(Job.status.in_(['queued','running'])))]
        raise
    finally:
        stop.set();await asyncio.wait_for(worker,30)
        monitor_results=await asyncio.gather(watch,return_exceptions=True)
        for result in monitor_results:
            if isinstance(result,BaseException):
                errors.append({'stage':'monitor','error':type(result).__name__+': '+str(result)})
                report['passed']=False;report['complete']=False
        scheduler.reception,scheduler._run_job=original_reception,original_dispatch
        try:save()
        except OSError as error:
            report['passed']=False;report['complete']=False
            report['report_write_error']=type(error).__name__
            (output/('failed-report-'+uuid4().hex+'.json')).write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
            raise
        finally:engine.dispose()
    print(json.dumps({k:v for k,v in report.items() if k not in ('samples','latencies','source_files')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=1800);parser.add_argument('--output',type=Path)
    parser.add_argument('--postgres-url-env',help='Environment variable containing a local isolated beta_observation PostgreSQL URL')
    args=parser.parse_args()
    if args.seconds<10:parser.error('At least 10 seconds required')
    postgres_url=os.environ.get(args.postgres_url_env) if args.postgres_url_env else None
    if args.postgres_url_env and not postgres_url:parser.error('Named PostgreSQL URL variable is empty')
    asyncio.run(observe(args.seconds,args.output or Path('private')/('scheduler-observation-'+uuid4().hex),postgres_url))
