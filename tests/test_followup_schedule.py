import asyncio
import json
from datetime import datetime, timedelta, timezone
import pytest
from sqlalchemy import select
from beta.db import Job, Record
from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.followup_schedule import due_time, cancel_orphans
from test_followup_horizon import seeded, START


def origin(tmp_path):
    sessions,jid,sid=seeded(tmp_path)
    with sessions() as db:
        job=db.get(Job,jid);job.kind='reception'
        session=db.get(Record,sid);session.payload={**session.payload,'followup':None}
        db.commit()
    return sessions,jid,sid


def invoke(sessions,jid,sid,args,key='schedule'):
    with sessions() as db:
        session=db.get(Record,sid);snapshot=db.get(Record,session.payload['release_id']).payload
        result=CatalogExecutor(db,session,snapshot,session.revision,origin_job_id=jid).execute('schedule_followup',args,key)
        db.commit();return result


@pytest.mark.parametrize('at,last,expected',[
    ('2026-11-28T19:00:00+08:00',None,'2026-11-28T20:00:00+08:00'),
    ('2026-11-28T20:00:00+08:00',None,'2026-11-29T20:00:00+08:00'),
    ('2026-11-28T21:00:00+08:00',None,'2026-11-29T20:00:00+08:00'),
    ('2026-11-28T19:00:00+08:00','2026-11-28T18:00:00+08:00','2026-11-29T20:00:00+08:00'),
    ('2026-12-31T21:00:00+08:00',None,'2027-01-01T20:00:00+08:00')])
def test_daily_uses_timezone_and_next_available_business_day(at,last,expected):
    assert due_time({'timing':'daily'},{'timezone':'Asia/Taipei'},datetime.fromisoformat(at),last).isoformat()==expected


def test_after_response_starts_at_commit_not_tool_call(tmp_path,monkeypatch):
    sessions,jid,sid=origin(tmp_path)
    clock=[datetime.fromisoformat(START)]
    monkeypatch.setattr('beta.followup_schedule.business_now',lambda:clock[0])
    class Model:
        def __init__(self,_):self.n=0
        async def stream(self,*args):
            self.n+=1
            if self.n==1:
                yield {'type':'tool','id':'s','name':'schedule_followup','arguments':json.dumps({'purpose':'contact_invitation','timing':'after_response'})}
            else:
                with sessions() as db:
                    task=db.scalar(select(Job).where(Job.kind=='followup'))
                    assert task.status=='waiting_response' and task.available_at is None
                    assert db.get(Record,sid).payload['followup']['status']=='awaiting_response'
                clock[0]+=timedelta(minutes=2)
                yield {'type':'text','text':'Here is the applicable reference fare with its conditions.'}
    with frozen_business_time(START):asyncio.run(reception(sessions,jid,Model))
    with sessions() as db:
        task=db.scalar(select(Job).where(Job.kind=='followup'))
        assert task.status=='scheduled'
        assert task.available_at.replace(tzinfo=timezone.utc)==(clock[0]+timedelta(minutes=5)).astimezone(timezone.utc)
        assert task.payload['response_id']==db.get(Job,jid).result['message_id']
        assert db.get(Record,sid).payload['followup']['job_id']==task.id


@pytest.mark.parametrize('ending',['error','new_customer','handoff','restart'])
def test_unfinished_origin_never_enables_staged_task(tmp_path,ending):
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START):
        result=invoke(sessions,jid,sid,{'purpose':'contact_invitation','timing':'after_response'})
    with sessions() as db:
        job=db.get(Job,jid);session=db.get(Record,sid)
        job.status={'error':'failed','restart':'interrupted'}.get(ending,'cancelled')
        if ending=='new_customer':session.revision+=1
        if ending=='handoff':session.payload={**session.payload,'handoff':'advisor'}
        db.commit()
    with sessions() as db:
        cancel_orphans(db);db.commit()
        task=db.get(Job,result['job_id'])
        assert task.status=='cancelled' and task.available_at is None
        assert db.get(Record,sid).payload['followup']['status']=='cancelled'


def test_repeated_call_is_idempotent_and_distinct_call_does_not_duplicate(tmp_path):
    sessions,jid,sid=origin(tmp_path);args={'purpose':'value_followup','timing':'daily'}
    with frozen_business_time(START):
        first=invoke(sessions,jid,sid,args)
        assert invoke(sessions,jid,sid,args)==first
        assert invoke(sessions,jid,sid,args,'second')['reason']=='followup_already_pending'
    with sessions() as db:assert len(list(db.scalars(select(Job).where(Job.kind=='followup'))))==1


def test_completed_followup_can_schedule_next_without_revision_unique_collision(tmp_path):
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START):first=invoke(sessions,jid,sid,{'purpose':'value_followup','timing':'daily'})
    with sessions() as db:
        prior=db.get(Job,first['job_id']);prior.status='completed'
        db.commit()
    with frozen_business_time(START):second=invoke(sessions,jid,sid,{'purpose':'value_followup','timing':'daily'},'later')
    assert first['job_id']!=second['job_id'] and second['status']=='success'


@pytest.mark.parametrize('timing',['daily','after_response'])
def test_wait_can_schedule_next_daily_but_cannot_start_after_reply_delay(tmp_path,timing):
    sessions,jid,sid=seeded(tmp_path)
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield {'type':'tool','id':'s','name':'schedule_followup','arguments':json.dumps({'purpose':'value_followup','timing':timing})}
            yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"No new value today"}'}
    with frozen_business_time(START):asyncio.run(reception(sessions,jid,Model))
    with sessions() as db:
        task=db.scalar(select(Job).where(Job.kind=='followup',Job.id!=jid))
        if timing=='daily':
            assert task.status=='scheduled' and task.payload['response_id'] is None
        else:
            assert task.status=='cancelled' and task.result['reason']=='no_completed_reply_for_delay'
        if timing=='daily':assert db.get(Record,sid).payload['followup']['job_id']==task.id
        assert db.get(Job,jid).result['sent'] is False


def test_explicit_date_passed_during_generation_is_cancelled_not_silently_rescheduled(tmp_path):
    from beta.followup_schedule import finish_turn
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START):
        result=invoke(sessions,jid,sid,{'purpose':'value_followup','due_at':'2026-11-28T12:01:00+08:00'})
    with frozen_business_time('2026-11-28T12:02:00+08:00'),sessions() as db:
        j=db.get(Job,jid);j.status='completed';s=db.get(Record,sid)
        finish_turn(db,j,s,{},'reply')
        assert db.get(Job,result['job_id']).result['reason']=='explicit_time_elapsed_before_completion'


def test_schedule_policy_values_validated_at_release_boundary():
    from beta.config import Policy
    for value in ['25:00','20:80','8pm']:
        with pytest.raises(ValueError):Policy(followup_daily_at=value)
    with pytest.raises(ValueError):Policy(followup_reply_delay_minutes=0)
    assert due_time({'timing':'after_response','purpose':'contact_invitation'},{'followup_reply_delay_minutes':12},datetime.fromisoformat(START)).minute==12


@pytest.mark.parametrize('minutes',[60,90])
def test_alternative_introduction_uses_own_configured_delay_from_commit(tmp_path,minutes):
    from beta.followup_schedule import finish_turn
    sessions,jid,sid=origin(tmp_path)
    with sessions() as db:
        s=db.get(Record,sid);r=db.get(Record,s.payload['release_id'])
        r.payload={**r.payload,'config':{**r.payload['config'],'policy':{**r.payload['config']['policy'],'followup_alternative_delay_minutes':minutes}}}
        db.commit()
    with frozen_business_time(START):result=invoke(sessions,jid,sid,{'purpose':'alternative_introduction','timing':'after_response'})
    completed=datetime.fromisoformat(START)+timedelta(minutes=3)
    with frozen_business_time(completed),sessions() as db:
        s=db.get(Record,sid);policy=db.get(Record,s.payload['release_id']).payload['config']['policy']
        job=db.get(Job,jid);job.status='completed'
        finish_turn(db,job,s,policy,'reply')
        task=db.get(Job,result['job_id'])
        assert task.available_at==completed+timedelta(minutes=minutes)
        assert task.payload['purpose']=='alternative_introduction'
        assert not db.get(Record,s.payload['trip_id']).payload['selected_route']['value']
        assert due_time({'purpose':'contact_invitation','timing':'after_response'},policy,completed)==completed+timedelta(minutes=5)


def test_customer_refusal_cancels_staged_arrangement_before_activation(tmp_path):
    from beta.db import put
    sessions,jid,sid=origin(tmp_path)
    with frozen_business_time(START):
        result=invoke(sessions,jid,sid,{'purpose':'contact_invitation','timing':'after_response'})
    with sessions() as db:
        session=db.get(Record,sid);snapshot=db.get(Record,session.payload['release_id']).payload
        msg=put(db,'message',{'role':'user','content':'Please stay on this platform.'},owner=sid)
        CatalogExecutor(db,session,snapshot,session.revision,origin_job_id=jid).execute('update_communication',{
            'field':'channel_preference','value':'current_platform','source_id':msg.id,'quote':msg.payload['content']},'refusal')
        db.commit()
        assert db.get(Job,result['job_id']).status=='cancelled'
        assert db.get(Job,result['job_id']).result['reason']=='customer_prefers_current_platform'
