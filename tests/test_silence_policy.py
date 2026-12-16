from datetime import datetime, timedelta
from copy import deepcopy
from sqlalchemy import select
import pytest
from beta.db import Job, Record, put
from beta.business_clock import frozen_business_time
from beta.followup_schedule import finish_turn
from beta.followups import prepare_followup
from test_followup_schedule import origin
from test_followup_horizon import START


def completed(tmp_path, *, enabled=True):
    sessions,jid,sid=origin(tmp_path)
    with sessions() as db:
        session=db.get(Record,sid)
        release=db.get(Record,session.payload['release_id'])
        payload=deepcopy(release.payload)
        payload['config']['policy']['silence_evaluation_enabled']=enabled
        release.payload={**payload}
        source=db.scalar(select(Record).where(Record.owner==sid,Record.kind=='message'))
        response=put(db,'message',{'role':'assistant','content':'Here is a useful reference itinerary.'},owner=sid)
        job=db.get(Job,jid);job.status='completed'
        job.payload={**job.payload,'message_id':source.id,'revision':session.revision}
        response_id=response.id;db.commit()
    return sessions,jid,sid,response_id


def finish(sessions,jid,sid,response_id):
    with frozen_business_time(START),sessions() as db:
        session=db.get(Record,sid)
        policy=db.get(Record,session.payload['release_id']).payload['config']['policy']
        finish_turn(db,db.get(Job,jid),session,policy,response_id);db.commit()


def test_completed_reply_gets_one_evaluation_not_an_automatic_message(tmp_path):
    args=completed(tmp_path);finish(*args);finish(*args)
    sessions,jid,sid,_=args
    with sessions() as db:
        tasks=list(db.scalars(select(Job).where(Job.kind=='followup')))
        assert len(tasks)==1 and tasks[0].payload['purpose']=='value_followup'
        assert tasks[0].payload['scheduling_source']=='silence_policy'
        assert tasks[0].status=='scheduled'
        assert len(list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message'))))==2
        tasks[0].status='completed';db.commit()
    finish(*args)
    with sessions() as db:assert len(list(db.scalars(select(Job).where(Job.kind=='followup'))))==1


@pytest.mark.parametrize('reason',['disabled','human','declined','proactive','operator','superseded'])
def test_policy_respects_boundaries_and_does_not_recur(tmp_path,reason):
    args=completed(tmp_path,enabled=reason!='disabled');sessions,jid,sid,_=args
    with sessions() as db:
        job=db.get(Job,jid);s=db.get(Record,sid)
        if reason=='human':s.payload={**s.payload,'handoff':'advisor'}
        if reason=='declined':
            source=db.get(Record,job.payload['message_id'])
            source.payload={**source.payload,'content':'Please do not contact me again.'}
            s.payload={**s.payload,'communication':{'proactive_permission':{'state':'known','value':'declined',
                'evidence':[{'source_id':source.id,'source_kind':'customer_event','quote':source.payload['content']}]}}}
        if reason=='proactive':job.kind='followup'
        if reason=='operator':job.payload={**job.payload,'trigger':'advisor_supplement'}
        if reason=='superseded':s.revision+=1
        db.commit()
    finish(*args)
    with sessions() as db:
        assert not list(db.scalars(select(Job).where(Job.kind=='followup',Job.id!=jid)))


@pytest.mark.parametrize('action', ['acknowledgement', 'wait'])
def test_closing_is_not_a_new_sales_opportunity_or_permanent_opt_out(tmp_path,action):
    args=completed(tmp_path)
    sessions,jid,sid,rid=args
    with sessions() as db:
        db.get(Job,jid).result={'action':action}
        db.commit()
    finish(sessions,jid,sid,rid if action=='acknowledgement' else None)
    with sessions() as db:
        assert not db.scalar(select(Job).where(Job.kind=='followup'))
        session=db.get(Record,sid)
        session.revision+=1
        source=put(db,'message',dict(role='user',content='I have another question.'),owner=sid)
        response=put(db,'message',dict(role='assistant',content='Here is a new itinerary.'),owner=sid)
        origin=Job(kind='reception',dedup_key='next',owner=sid,status='completed',
                   payload=dict(revision=session.revision,message_id=source.id),
                   result={'action':'consultation'})
        db.add(origin)
        db.commit()
        next_id,reply_id=origin.id,response.id
    finish(sessions,next_id,sid,reply_id)
    with sessions() as db:
        task,=db.scalars(select(Job).where(Job.kind=='followup')).all()
        assert task.payload['response_id']==reply_id


def test_new_customer_revision_cancels_due_evaluation(tmp_path):
    args=completed(tmp_path);finish(*args);sessions,_,sid,_=args
    with sessions() as db:
        task=db.scalar(select(Job).where(Job.kind=='followup'));tid=task.id;task.status='running'
        db.get(Record,sid).revision+=1;db.commit()
    with frozen_business_time(datetime.fromisoformat(START)+timedelta(minutes=6)):
        assert not prepare_followup(sessions,tid)
    with sessions() as db:assert db.get(Job,tid).status=='cancelled'
