import asyncio
import json
import pytest
from sqlalchemy import select
from beta.db import Record, Job, put
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.budget import BudgetExhausted
from beta.evaluation import evaluate
from test_boundaries import env


def start(env, monkeypatch):
    monkeypatch.setattr('beta.evaluation.load_suite', lambda:[{
        'id':'checkpoint','mode':'sales','turns':['Hello','Two people'],
        'rubric':'answer','critical':False,'held_out':False}])
    with env[1]() as db:
        config=default_configuration('test');config['provider']='test'
        release=put(db,'release',compile_catalog_release(config,{},trial=True))
        job=Job(kind='evaluation',status='running',dedup_key='checkpoint',owner=release.id,
                payload={'release_id':release.id,'critical_repeats':1})
        db.add(job);db.commit();return job.id


def resume(env, jid):
    with env[1]() as db:
        job=db.get(Job,jid);job.status='running';db.commit()


def test_resume_judge_budget_pause_does_not_replay_dialogue(env,monkeypatch):
    jid=start(env,monkeypatch);calls=[];judges=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,*args):
            if system.startswith('评估接待演练'):
                judges.append(1)
                if len(judges)==1:raise BudgetExhausted('judge budget')
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':[],'explanation':'test'})}
            else:
                calls.append(1);yield {'type':'text','text':'Understood'}
    asyncio.run(evaluate(env[1],jid,Model))
    with env[1]() as db:
        assert db.get(Job,jid).status=='paused'
    resume(env,jid)
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==2 and len(judges)==2
    with env[1]() as db:
        assert db.get(Job,jid).status=='completed'
        assert len(list(db.scalars(select(Record).where(Record.kind=='session'))))==1


def test_crash_after_committed_turn_recovers_without_another_call(env,monkeypatch):
    import beta.evaluation as module
    jid=start(env,monkeypatch);original=module.reception;calls=[]
    class Shutdown(BaseException):pass
    async def crash(*args):
        await original(*args)
        raise Shutdown()
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,*args):
            if system.startswith('评估接待演练'):
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':[],'explanation':'test'})}
            else:
                calls.append(1);yield {'type':'text','text':'Understood'}
    monkeypatch.setattr(module,'reception',crash)
    with pytest.raises(Shutdown):asyncio.run(evaluate(env[1],jid,Model))
    monkeypatch.setattr(module,'reception',original)
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==2
    with env[1]() as db:
        assert db.get(Job,jid).status=='completed'


def test_uncertain_interrupted_turn_is_not_replayed(env,monkeypatch):
    jid=start(env,monkeypatch);calls=[]
    class Shutdown(BaseException):pass
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            calls.append(1)
            raise Shutdown()
            yield
    with pytest.raises(Shutdown):asyncio.run(evaluate(env[1],jid,Model))
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==1
    with env[1]() as db:
        job=db.get(Job,jid)
        assert job.status=='paused' and job.result['pause_reason']=='interrupted_action_requires_review'


@pytest.mark.parametrize('status',['completed','cancelled','evaluation_pending'])
def test_terminal_followup_is_recovered_without_recreating_task(env,status):
    from beta.evaluation_checkpoint import save, recover_pending
    with env[1]() as db:
        parent=Job(kind='evaluation',status='running',dedup_key='parent',owner='test',payload={})
        due=Job(kind='followup',status=status,dedup_key='due',owner='session',payload={},result={'sent':False})
        db.add_all([parent,due]);db.flush()
        save(db,'checkpoint',parent.id,session_id='session',dialogue=[],pending={
            'kind':'followup','job_id':due.id,'event':{'expected_status':status},
            'business_time':'2026-11-28T12:10:00+08:00'})
        assert recover_pending(db,'checkpoint',parent.id)
        saved=db.get(Record,'checkpoint').payload
        assert saved['pending'] is None and saved['failure'] is None
        assert saved['dialogue'][0]['job_status']==status
        assert recover_pending(db,'checkpoint',parent.id)
        assert len(saved['dialogue'])==1
