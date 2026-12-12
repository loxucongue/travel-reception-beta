import asyncio
from datetime import datetime
import pytest
from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception
from beta.customer_events import receive_customer
from beta.db import Job, Record, put, uid
from beta.domain import Customer, TripNeeds
from beta.execution_guard import Superseded
from beta.replay_timing import observe_tail, timing_audit
from test_boundaries import env


def test_order_and_attribution():
    rows = [{'business_time':'2026-11-10T23:06:58.277Z', 'input':'11日',
             'metrics':{'first_effective_seconds':50.437, 'total_seconds':58.42}},
            {'background_task':{}},
            {'business_time':'2026-11-10T23:07:14.538Z','input':'2～3位'}]
    result = timing_audit(rows)
    assert result['gaps'][0]['gap_seconds'] == 16.261
    assert result['gaps'][0]['timing'] == 'before_first_result'
    assert result['review_required']
    rows[0]['metrics']['first_effective_seconds'] = 10
    assert timing_audit(rows)['gaps'][0]['timing'] == 'possibly_interrupted'
    rows[0]['metrics']['total_seconds'] = 12
    assert not timing_audit(rows)['review_required']
    audit = timing_audit(rows, [{'direction':'incoming','timestamp':'2026-11-10T23:07:01.277Z'}])
    assert audit['gaps'][0]['gap_seconds']==3
    assert audit['review_required']
    with pytest.raises(ValueError):
        timing_audit(rows[::-1])


@pytest.mark.parametrize('declined', [True, False])
def test_arrival_during_model_and_silence_after_last_turn(env,declined):
    sessions=env[1]
    with sessions() as db:
        cfg=default_configuration('test')
        cfg['provider']='test'
        cfg['policy'].update(silence_evaluation_enabled=True,followup_reply_delay_minutes=5)
        release=put(db,'release',compile_catalog_release(cfg,{},trial=True))
        guest=put(db,'customer',Customer().model_dump(mode='json'))
        trip=put(db,'trip',TripNeeds(customer_id=guest.id).model_dump(mode='json'))
        s=put(db,'session',{'release_id':release.id,'mode':'sales','trip_id':trip.id,'evaluation':'race'})
        parent=Job(kind='evaluation',status='running',owner=s.id,dedup_key=uid(),payload={'release_id':release.id})
        db.add(parent);db.commit()
        sid,pid=s.id,parent.id

    async def simulate():
        entered,finish=asyncio.Event(),asyncio.Event()
        calls=[]
        class Offline:
            def __init__(self,profile):pass
            async def stream(self,system,messages,*args):
                calls.append(str(messages))
                if len(calls)==1:
                    entered.set()
                    await finish.wait()
                    yield {'type':'text','text':'stale'}
                elif len(calls)==2:
                    yield {'type':'text','text':'current'}
                else:
                    yield {'type':'text','text':'new value'}

        def incoming(clock,content):
            with sessions() as db:
                s=db.get(Record,sid)
                m=receive_customer(db,s,content,clock)
                if declined and content=='2～3位，請勿再主動聯絡':
                    s.payload={**s.payload,'communication':{'proactive_permission':{'state':'known','value':'declined',
                        'evidence':[{'source_id':m.id,'source_kind':'customer_event'}]}}}
                j=Job(kind='evaluation_turn',status='running',dedup_key=uid(),owner=sid,
                      payload={'revision':s.revision,'message_id':m.id})
                db.add(j);db.commit()
                return j.id
        first='2026-11-10T23:06:58.277Z'
        second='2026-11-10T23:07:14.538Z'
        with frozen_business_time(first):
            old=incoming(first,'桃花11日')
            pending=asyncio.create_task(reception(sessions,old,Offline))
            await asyncio.wait_for(entered.wait(),3)
        with frozen_business_time(second):
            latest='2～3位，請勿再主動聯絡' if declined else '2～3位'
            new=incoming(second,latest)
            finish.set()
            try:
                await pending
            except Superseded:
                pass
            await reception(sessions,new,Offline)
        rows=[{'input':latest,'business_time':second}]
        receipt=await observe_tail(sessions,pid,uid(),sid,rows,Offline)
        assert datetime.fromisoformat(receipt['through'])>datetime.fromisoformat(second)
        assert '桃花11日' in calls[1] and '2～3位' in calls[1]
        with sessions() as db:
            assert db.get(Job,old).status=='cancelled'
            messages=[r.payload['content'] for r in db.scalars(select(Record).where(
                Record.kind=='message',Record.owner==sid)) if r.payload['role']=='assistant']
            assert 'stale' not in messages and 'current' in messages
        assert receipt['events']==(0 if declined else 1)
        if not declined:
            assert rows[-1]['output']=='new value'
            assert rows[-1]['background_task']['kind']=='followup'
    asyncio.run(simulate())
