import asyncio
import pytest
from sqlalchemy import select
from beta.db import Record,Job,put
from beta.domain import Claim,Evidence
from beta.business_clock import frozen_business_time
from beta.execution_guard import current,Superseded
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.followups import prepare_followup
from beta.followup_schedule import arrange,finish_turn
from test_followup_schedule import origin,START
from test_human_control import case,operator,START as ADVISOR_START
from test_boundaries import env


def contact(db,sid,value,enabled=True):
    s=db.get(Record,sid)
    source=db.scalar(select(Record).where(Record.owner==sid,Record.kind=='message',Record.payload['role'].as_string()=='user'))
    s.payload={**s.payload,'communication':{'contact_status':Claim(value=value,state='known',evidence=[
        Evidence(source_id=source.id,source_kind='customer_event',quote=source.payload['content'])]).model_dump(mode='json')}}
    r=db.get(Record,s.payload['release_id'])
    r.payload={**r.payload,'config':{**r.payload['config'],'policy':{**r.payload['config']['policy'],
        'stop_followups_after_contact_added':enabled}}}
    return s,r.payload


@pytest.mark.parametrize('value,enabled,blocked',[
    ('customer_reports_added',True,True),('provided',True,False),
    ('unusable',True,False),('customer_reports_added',False,False)])
def test_frozen_policy_distinguishes_added_from_provided_and_controls_due_jobs(tmp_path,value,enabled,blocked):
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START),sessions() as db:
        s,snapshot=contact(db,sid,value,enabled)
        result=arrange(db,s,snapshot,{'purpose':'value_followup','timing':'daily'})
        if blocked:
            assert result['reason']=='customer_reports_external_contact_added'
        else:assert result['status']=='success'
        job=db.get(Job,jid);job.kind='followup';job.payload={**job.payload,'purpose':'value_followup'}
        db.commit()
    with frozen_business_time(START):assert prepare_followup(sessions,jid) is not blocked
    with sessions() as db:
        if blocked:assert db.get(Job,jid).result['reason']=='customer_reports_external_contact_added'


def test_communication_update_cancels_all_existing_proactive_work_without_stopping_inbound(tmp_path):
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START),sessions() as db:
        s=db.get(Record,sid);snapshot=db.get(Record,s.payload['release_id']).payload
        source=put(db,'message',{'role':'user','content':'I added the advisor. Can you still explain the itinerary here?'},owner=sid)
        tasks=[]
        for status in ['scheduled','queued','waiting_response','evaluation_pending','running']:
            j=Job(kind='followup',owner=sid,status=status,dedup_key=status,payload={'revision':s.revision,'purpose':'value_followup'})
            db.add(j);db.flush();tasks.append(j.id)
        s.payload={**s.payload,'followup':{'job_id':tasks[-1],'status':'pending'},
            'advisor_followup':{'job_id':tasks[-1],'revision':s.revision}}
        db.flush()
        result=CatalogExecutor(db,s,snapshot,s.revision,jid).execute('update_communication',{
            'field':'contact_status','value':'customer_reports_added','source_id':source.id,'quote':'I added the advisor.'},'update-added')
        assert result['status']=='success'
        db.commit()
        assert all(db.get(Job,t).status=='cancelled' for t in tasks)
        assert s.payload['advisor_followup'] is None
        assert s.payload['followup']['status']=='cancelled'
        assert not s.payload.get('handoff')
        current(db,jid)  # ordinary inbound response remains authorized
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):yield {'type':'text','text':'Yes, we can continue discussing the itinerary here.'}
    with frozen_business_time(START):asyncio.run(reception(sessions,jid,Model))
    with sessions() as db:assert db.get(Job,jid).status=='completed'


def test_staged_plan_rechecks_contact_at_reply_commit(tmp_path):
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START),sessions() as db:
        s=db.get(Record,sid);snapshot=db.get(Record,s.payload['release_id']).payload
        result=arrange(db,s,snapshot,{'purpose':'value_followup','timing':'after_response'},jid)
        s,snapshot=contact(db,sid,'customer_reports_added')
        j=db.get(Job,jid);j.status='completed'
        finish_turn(db,j,s,snapshot['config']['policy'],'reply')
        assert db.get(Job,result['job_id']).status=='cancelled'
        assert db.get(Job,result['job_id']).available_at is None


def test_inflight_output_is_discarded_if_contact_added_during_generation(tmp_path):
    sessions,jid,sid=origin(tmp_path)
    with sessions() as db:
        j=db.get(Job,jid);j.kind='followup';j.payload={**j.payload,'purpose':'value_followup'};db.commit()
        before=len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            with sessions() as db:contact(db,sid,'customer_reports_added');db.commit()
            yield {'type':'text','text':'This proactive message must not be committed.'}
    with frozen_business_time(START),pytest.raises(Superseded,match='external_contact_added'):
        asyncio.run(reception(sessions,jid,Model))
    with sessions() as db:assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))==before


def test_advisor_reply_does_not_schedule_after_added(env):
    c,sid=case(env)
    with env[1]() as db:contact(db,sid,'customer_reports_added');db.commit()
    with frozen_business_time(ADVISOR_START):r=operator(c,sid,'advisor_reply',content='The question has been answered.')
    assert r.status_code==200
    assert r.json()['followup_not_scheduled']=='customer_reports_external_contact_added'
    with env[1]() as db:
        assert db.get(Record,sid).payload['handoff']
        assert db.get(Record,sid).payload['advisor_followup'] is None
