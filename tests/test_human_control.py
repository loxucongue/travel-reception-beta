import asyncio
import json
import pytest
from sqlalchemy import select
from beta.db import Job, Record
from beta.business_clock import frozen_business_time
from beta.execution_guard import current, Superseded
from beta.catalog_runtime import reception
from beta.catalog_execution import CatalogExecutor
from beta.followups import prepare_followup
from test_boundaries import env,client,create_session

START='2026-12-05T10:00:00+08:00'
DUE='2026-12-05T10:30:00+08:00'


def case(env):
    c=client(env);_,_,s=create_session(c)
    with frozen_business_time(START):c.post(f"/api/sessions/{s['id']}/messages",json={'content':'I need advice about this trip','request_id':'first_customer'})
    return c,s['id']


def operator(c,sid,action,request='operator_request',content=''):
    s=next(s for s in c.get('/api/records/session').json() if s['id']==sid)
    return c.post(f'/api/sessions/{sid}/operator',json={'action':action,'content':content,'revision':s['revision'],'request_id':request})


def reply(env):
    c,sid=case(env)
    with frozen_business_time(START):r=operator(c,sid,'advisor_reply',content='I am checking the requested room for you.')
    assert r.status_code==200,r.text
    return c,sid,r.json()['followup_job_id']


def test_advisor_reply_is_logged_once_and_duplicate_does_not_restart_clock(env):
    c,sid,jid=reply(env)
    with env[1]() as db:
        event=db.scalar(select(Record).where(Record.kind=='operator_event',Record.owner==sid))
        body={k:v for k,v in event.payload['request'].items() if k!='actor_id'}
    with frozen_business_time('2026-12-05T10:10:00+08:00'):
        duplicate=c.post(f'/api/sessions/{sid}/operator',json=body)
    assert duplicate.json()['followup_job_id']==jid
    with env[1]() as db:
        assert db.get(Job,jid).available_at.hour==2 and db.get(Job,jid).available_at.minute==30
        messages=list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid)))
        assert len(messages)==2 and messages[-1].payload['actor']=='advisor'


def test_another_advisor_reply_restarts_wait_and_new_customer_returns_to_human(env):
    c,sid,old=reply(env)
    with frozen_business_time('2026-12-05T10:20:00+08:00'):
        new=operator(c,sid,'advisor_reply','second_advisor','Here is the confirmed answer.').json()['followup_job_id']
    with env[1]() as db:
        assert db.get(Job,old).status=='cancelled'
        assert db.get(Job,new).available_at.minute==50
    with frozen_business_time('2026-12-05T10:25:00+08:00'):
        incoming=c.post(f'/api/sessions/{sid}/messages',json={'content':'Thank you, one more question','request_id':'new_customer'}).json()
    with env[1]() as db:
        assert db.get(Job,new).status=='cancelled'
        assert db.get(Job,incoming['job_id']).result['held_for_advisor'] is True
        assert db.get(Record,sid).payload['handoff']
        assert db.get(Record,sid).payload['advisor_followup'] is None


@pytest.mark.parametrize('outcome',['wait','reply'])
def test_due_grant_allows_one_limited_turn_and_keeps_human_owner(env,outcome):
    c,sid,jid=reply(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    with frozen_business_time(START),env[1]() as db:
        with pytest.raises(Superseded):current(db,jid)
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,tools,*args):
            names={t['function']['name'] for t in tools}
            assert not {'schedule_followup','update_trip','revise_plan','update_communication'}&names
            assert 'one_light_followup_only' in system
            assert any(m['role']=='assistant' and '[Advisor reply]' not in m['content'] for m in messages)
            assert 'prior_replies_by_message_position' in system and 'advisor' in system
            if outcome=='wait':yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"Advisor is still checking; no useful followup"}'}
            else:yield {'type':'text','text':'You can continue discussing the details with your advisor here.'}
    with frozen_business_time(DUE):
        assert prepare_followup(env[1],jid)
        asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        s=db.get(Record,sid)
        assert s.payload['handoff'] and s.payload['advisor_followup'] is None
        assert db.get(Job,jid).status=='completed'
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))==(2 if outcome=='wait' else 3)
    incoming=c.post(f'/api/sessions/{sid}/messages',json={'content':'I have decided','request_id':'after_followup'}).json()
    assert c.get('/api/jobs/'+incoming['job_id']).json()['result']['held_for_advisor'] is True


def test_limited_grant_cannot_be_used_by_another_job_or_for_trip_edits(env):
    c,sid,jid=reply(env)
    with frozen_business_time(DUE),env[1]() as db:
        j=db.get(Job,jid);j.status='running';s=db.get(Record,sid)
        snapshot=db.get(Record,s.payload['release_id']).payload
        result=CatalogExecutor(db,s,snapshot,s.revision,origin_job_id=jid).execute('schedule_followup',
            {'purpose':'value_followup','timing':'daily'},'rogue-schedule')
        assert result['reason']=='advisor_followup_permission_only'
        result=CatalogExecutor(db,s,snapshot,s.revision,origin_job_id=jid).execute('present',
            {'kind':'introduction','ids':['route']},'rogue-intro')
        assert result['reason']=='advisor_followup_permission_only'
        other=Job(kind='reception',owner=sid,status='running',dedup_key='rogue',payload={'revision':s.revision})
        db.add(other);db.flush()
        with pytest.raises(Superseded):current(db,other.id)


def test_takeover_during_generation_discards_generated_followup(env):
    c,sid,jid=reply(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            operator(c,sid,'takeover','takeover_again')
            yield {'type':'text','text':'Must not be committed'}
    with frozen_business_time(DUE),pytest.raises(Superseded):asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))==2


def test_explicit_resume_only_processes_latest_unanswered_customer(env):
    c,sid,jid=reply(env)
    first=operator(c,sid,'resume_ai','resume_answered').json()
    assert first['job_id'] is None
    operator(c,sid,'takeover','hold_again')
    c.post(f'/api/sessions/{sid}/messages',json={'content':'Latest question','request_id':'latest_customer'})
    resumed=operator(c,sid,'resume_ai','resume_latest').json()
    with env[1]() as db:
        j=db.get(Job,resumed['job_id']);s=db.get(Record,sid)
        assert j.status=='queued' and not s.payload['handoff']
        assert db.get(Record,j.payload['message_id']).payload['content']=='Latest question'
        assert db.get(Job,jid).status=='cancelled'


def test_operator_roles_revisions_and_disabled_policy(env):
    c,sid=case(env)
    body={'action':'takeover','revision':1,'request_id':'stale_action'}
    assert c.post(f'/api/sessions/{sid}/operator',json=body).status_code==409
    assert client(env,'annotator').post(f'/api/sessions/{sid}/operator',json=body).status_code==403
    with env[1]() as db:
        s=db.get(Record,sid);r=db.get(Record,s.payload['release_id'])
        r.payload={**r.payload,'config':{**r.payload['config'],'policy':{**r.payload['config']['policy'],'advisor_followup_enabled':False}}};db.commit()
    with frozen_business_time(START):r=operator(c,sid,'advisor_reply',content='Advisor answer').json()
    assert r['followup_not_scheduled']=='advisor_followup_disabled'
    assert 'followup_job_id' not in r


def test_annotation_replays_advisor_permission_not_full_reception(env,monkeypatch):
    from beta.db import public
    from beta.annotation_replay import annotated_case
    from beta.evaluation import evaluate
    from test_evaluation_lifecycle_background import start,verdict
    c,sid,jid=reply(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,tools,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            assert 'one_light_followup_only' in system
            assert any(m['role']=='assistant' and '[Advisor reply]' not in m['content'] for m in messages)
            assert 'prior_replies_by_message_position' in system and 'advisor' in system
            assert 'update_trip' not in {t['function']['name'] for t in tools}
            yield {'type':'text','text':'Your advisor can continue helping with that arrangement.'}
    with frozen_business_time(DUE):asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        s=db.get(Record,sid);j=db.get(Job,jid)
        annotation={'message_id':j.result['message_id'],'reason':'Keep advisor continuity','expected':'One light followup',
            'snapshot':{'session':public(s),'release':public(db.get(Record,s.payload['release_id'])),
                'events':[public(e) for e in db.scalars(select(Record).where(Record.owner==sid).order_by(Record.created_at,Record.id))]}}
    case_data=annotated_case(annotation)
    assert case_data['turns']==[]
    assert case_data['fixture']['events'][0]['advisor_history_index']==1
    assert case_data['fixture']['history'][1]['actor']=='advisor'
    eid=start(env,monkeypatch,case_data)
    asyncio.run(evaluate(env[1],eid,Model))
    with env[1]() as db:
        outcome=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==eid)).payload
        assert not outcome['failure'],outcome
        s=db.get(Record,outcome['session_id'])
        assert s.payload['handoff'] and s.payload['advisor_followup'] is None
    marker=next(e for e in annotation['snapshot']['events'] if e['kind']=='decision_start')
    marker['data']['advisor_message_id']='missing'
    with pytest.raises(ValueError,match='permission source'):annotated_case(annotation)


def test_replay_operator_intervention_revokes_existing_single_task_grant(env):
    from beta.evaluation_fixtures import apply_intervention
    c,sid,jid=reply(env)
    with frozen_business_time(DUE),env[1]() as db:
        j=db.get(Job,jid);j.status='running'
        apply_intervention(db,db.get(Record,sid),{'intervention':'handoff'})
        db.commit()
        assert prepare_followup(env[1],jid) is False
    with env[1]() as db:
        assert db.get(Job,jid).status=='cancelled'
        assert db.get(Record,sid).payload['advisor_followup'] is None
