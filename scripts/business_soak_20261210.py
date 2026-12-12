"""Local 30-minute scheduler/storage probe, never a paid model or server load claim."""
import argparse,asyncio,json,os,sys,time
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from sqlalchemy import create_engine,select,func
from sqlalchemy.orm import sessionmaker
from beta.db import Base,Record,Job,put,uid
from beta.domain import TripNeeds
from beta.customer_events import receive_customer
from beta.business_clock import business_now
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog_runtime import reception
from scripts.lifecycle_catalog import lifecycle_catalog
import beta.worker as worker_module
import beta.memory as memory_module


class ProbeProvider:
    def __init__(self,*args):self.round=0
    async def stream(self,system,messages,*args,**kwargs):
        if system.startswith('将对话整理'):
            await asyncio.sleep(10)
            data=json.loads(messages[-1]['content'])
            yield {'type':'text','text':json.dumps({'summary':'Local deterministic probe history.',
                'event_ids':[data['recent_events'][-1]['id']]})}
            return
        self.round+=1
        await asyncio.sleep(1)
        if self.round==1:
            yield {'type':'tool','id':'probe','name':'read_catalog',
                   'arguments':json.dumps({'ids':['jiangnan-5d'],'dimensions':['included']})}
        else:yield {'type':'text','text':'Local scheduler probe completed; this is not a model-quality result.'}


async def run(seconds, candidate=None):
    os.environ['PAID_MODELS_ENABLED']='false'
    root=Path('private/business-quality-20261210')
    source=Path(candidate) if candidate else root/'candidate-v2'
    run_id=uid();path=(source if candidate else root)/('soak-'+run_id+'.db')
    print(path, flush=True)
    if path.exists():raise ValueError('Fresh isolated database required')
    engine=create_engine('sqlite:///'+str(path),connect_args={'check_same_thread':False,'timeout':20})
    Base.metadata.create_all(engine);sessions=sessionmaker(engine,expire_on_commit=False)
    graph=json.loads((source/'catalog.json').read_text('utf8'));cfg=json.loads((source/'configuration.json').read_text('utf8'));cfg['provider']='deterministic-local'
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    ids=[]
    with sessions() as db:
        release=put(db,'release',snapshot)
        for i in range(2):
            trip=put(db,'trip',TripNeeds(customer_id='probe-'+str(i)).model_dump(mode='json'))
            s=put(db,'session',{'release_id':release.id,'mode':'sales','trip_id':trip.id})
            ids.append(s.id)
        db.commit()
    original_summary=memory_module.summarize
    async def probe_reply(sessions,jid):await reception(sessions,jid,ProbeProvider)
    async def probe_summary(sessions,jid):await original_summary(sessions,jid,ProbeProvider)
    worker_module.reception=probe_reply;memory_module.summarize=probe_summary
    stop=asyncio.Event();started=time.monotonic();deadline=started+seconds
    runner=asyncio.create_task(worker_module.worker(sessions,stop));results=[];samples=[]
    async def customer(sid):
        index=0
        while time.monotonic()<deadline-20:
            begin=time.monotonic()
            with sessions() as db:
                s=db.get(Record,sid)
                m=receive_customer(db,s,'Local probe '+str(index),business_now().isoformat())
                j=Job(kind='reception',owner=sid,dedup_key=uid(),payload={'revision':s.revision,'message_id':m.id})
                db.add(j);db.commit();jid=j.id
            while True:
                await asyncio.sleep(.25)
                with sessions() as db:
                    j=db.get(Job,jid)
                    if j.status not in ('queued','running'):
                        results.append({'job_id':jid,'status':j.status,'error':j.error,'seconds':time.monotonic()-begin,'first':j.result.get('first_effective_seconds'),'calls':j.result.get('model_calls')});break
                if time.monotonic()-begin>120:raise TimeoutError('Probe job did not drain')
            index+=1
            interval = 12 if not candidate or index % 4 else 32
            await asyncio.sleep(max(0,min(interval-(time.monotonic()-begin),deadline-time.monotonic())))
    async def observe():
        import psutil
        process=psutil.Process()
        while time.monotonic()<deadline:
            with sessions() as db:
                counts=[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
            samples.append({'elapsed':time.monotonic()-started,'rss_bytes':process.memory_info().rss,
                            'cpu_percent':process.cpu_percent(),'jobs':counts})
            await asyncio.sleep(min(5,max(0,deadline-time.monotonic())))
    error=None
    try:await asyncio.gather(*(customer(sid) for sid in ids),observe())
    except Exception as exc:error=type(exc).__name__+': '+str(exc)
    finally:
        stop.set();await asyncio.wait_for(runner,120)
    with sessions() as db:
        counts=[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
        cancelled=list(db.scalars(select(Job).where(Job.status=='cancelled')))
        reasons={}
        for task in cancelled:
            key=task.kind+':'+task.result.get('reason','unknown')
            reasons[key]=reasons.get(key,0)+1
        tools=list(db.scalars(select(Record).where(Record.kind=='tool')))
    report={'cancelled':reasons,'tool_calls':len(tools),'successes':sum(r.payload['result'].get('status')=='success' for r in tools),
            'intervals':[12,12,12,32] if candidate else [12],'candidate_digest':snapshot['digest'],'scope':'Local SQLite worker/runtime with deterministic provider; no network/model calls. Not test-server, PostgreSQL or real-model latency acceptance.',
            'elapsed_seconds':time.monotonic()-started,'requested_seconds':seconds,'error':error,
            'results':results,'samples':samples,'final_jobs':counts,'paid_calls':0}
    output=path.with_suffix('.json') if candidate else Path('private/business-quality-20261210/local-soak.json');output.write_text(json.dumps(report,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in report.items() if k not in ('results','samples')}),flush=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--seconds',type=int,default=1800);parser.add_argument('--candidate');args=parser.parse_args()
    if not 30<=args.seconds<=1800:raise ValueError('Probe duration must be 30..1800 seconds')
    asyncio.run(run(args.seconds,args.candidate))
