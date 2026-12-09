from sqlalchemy import select,func
from beta.db import Job
from test_boundaries import env,client,create_session

def test_activity_recovers_running_then_completed_without_recreating_task(env):
    c=client(env);_,_,s=create_session(c);sid=s['id']
    assert c.get(f'/api/sessions/{sid}/activity').json()=={'job':None}
    jid=c.post(f'/api/sessions/{sid}/messages',json={'content':'hello','request_id':'reload_request'}).json()['job_id']
    with env[1]() as db:
        db.get(Job,jid).status='running';db.commit()
    assert c.get(f'/api/sessions/{sid}/activity').json()['job']['id']==jid
    with env[1]() as db:
        j=db.get(Job,jid);j.status='completed';j.result={'message_id':'persisted','first_effective_seconds':2};db.commit()
    for _ in range(3):
        assert c.get(f'/api/sessions/{sid}/activity').json()['job']['result']['message_id']=='persisted'
    with env[1]() as db:assert db.scalar(select(func.count()).select_from(Job).where(Job.owner==sid))==1

def test_activity_rejects_other_annotator_and_ignores_future_followup(env):
    c=client(env);_,_,s=create_session(c);sid=s['id']
    with env[1]() as db:
        db.add(Job(kind='followup',owner=sid,dedup_key='future',status='scheduled',payload={}));db.commit()
    assert c.get(f'/api/sessions/{sid}/activity').json()['job'] is None
    other=client(env,'annotator')
    assert other.get(f'/api/sessions/{sid}/activity').status_code==403
