"""Free lifecycle checks. Replay arrival times with a synthetic provider in a disposable DB.

A merged turn's measured latency is used only for its last event. Earlier
fragments are deliberately held in flight as an interruption stress test.
No customer responses or sales outcomes are inferred from this experiment.
"""
import asyncio
from datetime import timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from sqlalchemy import select
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release
from beta.customer_events import receive_customer
from beta.db import Base,Job,Record,factory,put,uid
from beta.domain import Customer,TripNeeds
from beta.evaluation_background import run_background
from beta.replay_timing import timestamp,observe_tail
from beta.worker import _run_job
from scripts.advisor_readiness_20261212 import read,OUT


def arrivals(tape):
    turns={timestamp(t['business_time']):t['metrics'] for t in tape['dialogue'] if 'input' in t}
    events=[(timestamp(m['timestamp']),m['text']) for m in tape['case']['timeline']
            if m['direction']=='incoming' and not m['private'] and m['text']]
    if not events or tape['case']['incoming_attachment_count'] or not set(turns)<={t for t,_ in events}:
        raise ValueError('Missing raw text or timing evidence')
    for i,(t,words) in enumerate(events):
        gap=(events[i+1][0]-t).total_seconds() if i+1<len(events) else None
        if gap is not None and gap<0:
            raise ValueError('Out-of-order arrival')
        metrics=turns.get(t)
        duration=metrics['total_seconds'] if metrics else None
        interrupt=duration is None or (gap is not None and gap<=duration)
        if gap is None and duration is None:
            raise ValueError('Unmeasured final turn')
        yield t,words,dict(sequence=i+1, gap=gap, latency=duration,
                            stress_fragment=metrics is None, interrupt=interrupt,
                            before_effective=bool(metrics and gap is not None and gap<=metrics['first_effective_seconds']))


class Offline:
    def __init__(self,profile):pass

    async def stream(self,system,messages,*args):
        if 'system_scheduler' in messages[-1]['content']:
            yield {'type':'tool','id':'hold','name':'wait','arguments':json.dumps({'reason':'offline observation'})}
        else:
            yield {'type':'text','text':'[offline timing fixture]'}


async def replay(tape,sessions,snapshot):
    with sessions() as db:
        release=put(db,'release',snapshot)
        guest=put(db,'customer',Customer().model_dump(mode='json'))
        trip=put(db,'trip',TripNeeds(customer_id=guest.id).model_dump(mode='json'))
        session=put(db,'session',{'release_id':release.id,'trip_id':trip.id,
                                  'mode':tape['case']['mode'],'evaluation':'timing'})
        sid=session.id
        parent=Job(kind='evaluation',status='running',owner=sid,dedup_key=uid(),payload={'release_id':release.id})
        db.add(parent)
        db.commit()
        pid,key=parent.id,uid()
    pending=None
    rows,report=[],[]
    for t,words,check in arrivals(tape):
        if pending is None:
            await run_background(sessions,pid,key,sid,t-timedelta(microseconds=1),rows,Offline)
        with frozen_business_time(t), sessions() as db:
            s=db.get(Record,sid)
            message=receive_customer(db,s,words,t.isoformat())
            job=Job(kind='reception',status='running',dedup_key=uid(),owner=sid,
                    payload={'revision':s.revision,'message_id':message.id})
            db.add(job)
            db.commit()
            jid=job.id
        if pending:
            task,gate,old=pending
            gate.set()
            await task
            with sessions() as db:
                prior=db.get(Job,old)
                if prior.status!='cancelled' or prior.result.get('message_id'):
                    raise AssertionError('Superseded job committed')
            pending=None
        if check['interrupt']:
            entered,gate=asyncio.Event(),asyncio.Event()
            class Slow(Offline):
                async def stream(self,*args):
                    entered.set()
                    await gate.wait()
                    yield {'type':'text','text':'[stale]'}
            with frozen_business_time(t):
                task=asyncio.create_task(_run_job(sessions,jid,Slow))
                await asyncio.wait_for(entered.wait(),5)
                pending=task,gate,jid
        else:
            with frozen_business_time(t+timedelta(seconds=check['latency'])):
                await _run_job(sessions,jid,Offline)
            with sessions() as db:
                if db.get(Job,jid).status!='completed':
                    raise AssertionError('Current reply missing')
        rows.append({'input':words,'business_time':t.isoformat()})
        report.append(check)
    tail=await observe_tail(sessions,pid,key,sid,rows,Offline)
    with sessions() as db:
        messages=[r.payload for r in db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message'))]
        if any(m['content']=='[stale]' for m in messages) or sum(m['role']=='user' for m in messages)!=len(report):
            raise AssertionError('Stale output or lost input')
        if any(j['status'] not in ('completed','cancelled') for j in tail['jobs']):
            raise AssertionError('Incomplete scheduled task')
    return {'raw_events':report, 'tail':tail, 'source':'historical customer times; simulated replies and wait decisions'}


async def main():
    cfg=read('configuration.json')
    cfg['provider']='test'
    snapshot=compile_catalog_release(cfg,json.loads((OUT/'catalog.json').read_text('utf8')),trial=True)
    result={}
    with TemporaryDirectory() as temp:
        engine,sessions=factory('sqlite:///'+Path(temp,'events.db').as_posix())
        try:
            Base.metadata.create_all(engine)
            for name in ('870-B-1.json','1535-B-1.json'):
                result[name]=await replay(read(name),sessions,snapshot)
                events=result[name]['raw_events']
                print(name,len(events),'arrivals,',sum(e['interrupt'] for e in events),'interruptions,',
                      result[name]['tail']['events'],'tail events')
        finally:
            engine.dispose()
    (OUT/'arrival-checks.json').write_text(json.dumps(result,indent=2),'utf8')


if __name__=='__main__':
    asyncio.run(main())
