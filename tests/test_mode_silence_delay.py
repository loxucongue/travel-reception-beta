"""Delayed engagement is evaluated after a response, never a mandatory send."""
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from beta.config import Mode
from beta.db import Job, Record, put
from beta.followup_schedule import due_time, finish_turn
from test_followup_schedule import origin, invoke, START


def test_value_delay_does_not_change_other_methods():
    mode=Mode(name='test', goal='test',value_followup_minutes=15).model_dump()
    at=datetime.fromisoformat(START)
    for purpose, expected in [('contact_invitation',5),('value_followup',15),('alternative_introduction',60)]:
        args=dict(timing='after_response',purpose=purpose)
        assert due_time(args,{},at,mode=mode)==at+timedelta(minutes=expected)
    assert due_time(dict(timing='after_response',purpose='value_followup'),{},at)==at+timedelta(minutes=5)
    assert 'value_followup_minutes' not in Mode(name='other',goal='test').model_dump()
    for minutes in [0,1441]:
        with pytest.raises(ValueError):
            Mode(name='test',goal='test',value_followup_minutes=minutes)


@pytest.mark.parametrize('requested',[True,False])
def test_configured_delay_runs_once_from_completion(tmp_path,monkeypatch,requested):
    sessions,jid,sid=origin(tmp_path)
    clock=[datetime.fromisoformat(START)]
    monkeypatch.setattr('beta.followup_schedule.business_now',lambda:clock[0])
    with sessions() as db:
        s=db.get(Record,sid)
        release=db.get(Record,s.payload['release_id'])
        cfg=release.payload['config']
        cfg['modes'][s.payload['mode']]['value_followup_minutes']=15
        policy=cfg['policy']
        policy['silence_evaluation_enabled']=True
        from sqlalchemy.orm.attributes import flag_modified
        flag_modified(release,'payload')
        db.commit()
    if requested:
        assert invoke(sessions,jid,sid,dict(timing='after_response',purpose='value_followup'))['status']=='success'
    clock[0]+=timedelta(minutes=3)
    with sessions() as db:
        job=db.get(Job,jid)
        s=db.get(Record,sid)
        msg=put(db,'message',{'role':'user','content':'What about the train?'},owner=sid)
        reply=put(db,'message',{'role':'assistant','content':'Here is a suggestion.'},owner=sid)
        job.payload={**job.payload,'message_id':msg.id}
        job.status='completed'
        db.flush()
        for i in range(2):
            finish_turn(db,job,s,policy,reply.id)
            db.flush()
        tasks=db.scalars(select(Job).where(Job.kind=='followup',Job.status=='scheduled')).all()
        assert len(tasks)==1
        task=tasks[0]
        assert task.payload['response_id']==reply.id
        assert task.available_at.replace(tzinfo=timezone.utc)==(clock[0]+timedelta(minutes=15)).astimezone(timezone.utc)
