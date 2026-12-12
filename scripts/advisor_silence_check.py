"""Test the timer, reservations of control and actual visible receipts without a model."""
import asyncio
from datetime import datetime,timedelta
import json
from pathlib import Path
from tempfile import TemporaryDirectory

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import reception
from beta.consultation import rows
from beta.customer_events import receive_customer
from beta.db import Base,Record,Job,factory,put,uid
from beta.domain import TripNeeds
from beta.followups import prepare_followup
from beta.human_control import operate
from scripts.advisor_continuity_trial import WORK,candidate,write

T=datetime.fromisoformat('2026-12-12T12:00:00+08:00')
RID='au-cn-p11'


async def test_branch(sessions, snapshot, case):
    with frozen_business_time(T),sessions() as db:
        release=put(db,'release',snapshot)
        trip=put(db,'trip',TripNeeds(customer_id=uid()).model_dump(mode='json'))
        s=put(db,'session',dict(trip_id=trip.id,mode='sales',release_id=release.id))
        source=receive_customer(db,s,'我想看十一日，也想知道有哪些費用要另外付。',T.isoformat())
        e=CatalogExecutor(db,s,snapshot,s.revision)
        e.execute('update_trip',dict(field='concerns',topic='extras',value='團費外支出',state='known',
                  source_id=source.id,quote=source.payload['content'],concern_product=RID),uid())
        partial=e.execute('present',dict(kind='introduction',ids=[RID],introduction_limit=1),uid())
        material=partial['items'][0]['material_id']
        assert not partial['complete']
        put(db,'message',{'role':'assistant','content':'先給您看這張路線圖。'},owner=s.id)
        due=T+timedelta(minutes=15) if case!='tomorrow' else T+timedelta(days=1)
        scheduled=e.execute('schedule_followup',dict(purpose='value_followup',due_at=due.isoformat()),uid())
        assert scheduled['status']=='success',scheduled
        sid,jid=s.id,scheduled['job_id']
        db.commit()
    with sessions() as db:
        s=db.get(Record,sid)
        if case=='change':
            receive_customer(db,s,'不去珠峰，請改九日。',(T+timedelta(minutes=2)).isoformat())
        if case=='human':
            operate(db,s,'fixture',dict(action='takeover',revision=s.revision,request_id=uid(),content=''))
        if case=='stop':
            refusal=receive_customer(db,s,'先不要再傳。',(T+timedelta(minutes=2)).isoformat())
            executor=CatalogExecutor(db,s,snapshot,s.revision)
            executor.execute('update_communication',dict(field='proactive_permission',value='declined',
                source_id=refusal.id,quote=refusal.payload['content']),uid())
            assert executor.execute('schedule_followup',dict(purpose='value_followup',
                            due_at=due.isoformat()),uid())['status']=='not_applicable'
        job=db.get(Job,jid)
        if job.status=='scheduled':
            job.status='running'
        db.commit()
    if case=='expired':
        due=T+timedelta(days=snapshot['config']['policy']['followup_horizon_days']+1)
    class Fixture:
        def __init__(self,*args):
            self.n=0
        async def stream(self,system,messages,*args):
            self.n+=1
            if self.n>2:raise AssertionError('Unexpected loop')
            if self.n==1:
                assert 'extras' in system and material in system
            if case=='repeat' and self.n==1:
                name,params='present',dict(kind='recommendation',ids=[RID],material_ids=[material])
            elif case=='new':
                name,params='present',dict(kind='reply',ids=[RID],reply_fields=['excluded'],
                                           answer_to='extras',remaining='旅途中額外消費金額待核')
            else:
                name,params='wait',dict(reason='No further material in this fixture')
            yield dict(type='tool',id=uid(),name=name,arguments=json.dumps(params))
    with frozen_business_time(due):
        allowed=prepare_followup(sessions,jid)
        assert allowed==(case in ('new','repeat','tomorrow','none')),case
        if allowed:
            await reception(sessions,jid,Fixture)
    with sessions() as db:
        job=db.get(Job,jid)
        assert job.status==('completed' if allowed else 'cancelled'),(case,job.status,job.error)
        tools=[r.payload['result'] for r in rows(db,sid,'tool')]
        if case=='repeat':
            assert any(t.get('reason')=='same_catalogue_display_in_silence' for t in tools)
        if case=='expired':
            assert job.result['reason']=='followup_horizon_expired'
        assert len(list(rows(db,sid,'presentation')))==1
        assert not list(rows(db,sid,'contact_invitation'))
        answers=[r for r in rows(db,sid,'message') if r.payload.get('job_id')==job.id]
        assert len(answers)==int(case=='new')
        if answers:
            assert db.get(Record,trip.id).payload['pending_questions'][0]['answer_id']==answers[0].id
        return dict(case=case,status=job.status,reason=job.result.get('reason'),action=job.result.get('action'),
                    new_visible=len(answers),invites=0)


async def main():
    if not __debug__:raise RuntimeError('Assertions required')
    cfg,data=candidate()
    cfg['provider']='test'
    snapshot=compile_catalog_release(cfg,data,trial=True)
    with TemporaryDirectory() as temp:
        engine,sessions=factory('sqlite:///'+Path(temp,'silent.db').as_posix())
        try:
            Base.metadata.create_all(engine)
            tests=[await test_branch(sessions,snapshot,key) for key in
                    ('new','repeat','none','tomorrow','change','human','stop','expired')]
        finally:
            engine.dispose()
    write(WORK/'silence.json',dict(cases=tests,scope='Scripted decisions only',digest=snapshot['digest']))
    print(tests)


if __name__=='__main__':
    asyncio.run(main())
