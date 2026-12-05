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


def test_evaluator_settings_frozen_before_any_reception_calls(env,monkeypatch):
    jid=start(env,monkeypatch)
    initial={'model':'deepseek-flash','protocol':'openai','thinking':'disabled'}
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':initial}))
    class Stop(BaseException):pass
    calls=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            calls.append(1)
            raise Stop()
            yield
    with pytest.raises(Stop):asyncio.run(evaluate(env[1],jid,Model))
    with env[1]() as db:
        original=db.get(Job,jid).payload['judge_model_spec']
        assert original['model']=='deepseek-flash'
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'test':{**initial,'thinking':'enabled'}}))
    with pytest.raises(ValueError,match='Evaluator model profile changed'):
        asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==1
    with env[1]() as db:assert db.get(Job,jid).payload['judge_model_spec']==original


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


def test_budget_limited_answer_cannot_be_graded_as_full_acceptance(env, monkeypatch):
    jid = start(env, monkeypatch)
    async def partial(sessions, turn_id, provider_factory):
        with sessions() as db:
            job = db.get(Job, turn_id)
            reply = put(db, 'message', {'role':'assistant', 'content':'Some checks remain unfinished.',
                        'completion_scope':'budget_limited'}, owner=job.owner)
            job.status='completed'; job.result={'message_id':reply.id, 'completion_scope':'budget_limited'}
            db.commit()
    monkeypatch.setattr('beta.evaluation.reception', partial)
    async def forbidden_judge(*args, **kwargs):
        raise AssertionError('Partial answer must not enter acceptance grading')
    monkeypatch.setattr('beta.evaluation.assess_case', forbidden_judge)
    asyncio.run(evaluate(env[1], jid))
    with env[1]() as db:
        row=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert 'not full task acceptance' in row['failure']
        assert row['model_assessment'] is None
        assert row['dialogue'][0]['output']=='Some checks remain unfinished.'


def test_failed_turn_preserves_committed_tools_and_is_not_replayed(env, monkeypatch):
    jid = start(env, monkeypatch)
    calls = []

    async def fail_after_tool(sessions, turn_id, provider_factory):
        calls.append(turn_id)
        with sessions() as db:
            job = db.get(Job, turn_id)
            put(db, 'tool', {'name':'read_catalog', 'arguments':{'id':'route'},
                            'result':{'status':'success', 'facts':[]}}, owner=job.owner,id=turn_id+':0:0')
            db.commit()
        raise ValueError('Tool round limit reached; task incomplete')

    monkeypatch.setattr('beta.evaluation.reception', fail_after_tool)
    asyncio.run(evaluate(env[1], jid))
    with env[1]() as db:
        result = db.scalar(select(Record).where(Record.kind == 'evaluation_case', Record.owner == jid)).payload
        turn = result['dialogue'][0]
        assert turn['input'] == 'Hello' and turn['output'] == ''
        assert turn['job_status'] == 'failed' and 'round limit' in turn['error']
        assert turn['tool_evidence'][0]['name'] == 'read_catalog'
        assert result['model_assessment'] is None and result['failure']
        checkpoint = db.scalar(select(Record).where(Record.kind == 'evaluation_checkpoint', Record.owner == jid)).payload
        assert checkpoint['dialogue'] == result['dialogue']
    resume(env, jid)
    asyncio.run(evaluate(env[1], jid))
    assert len(calls) == 1


@pytest.mark.parametrize('status',['completed','cancelled','evaluation_pending'])
def test_terminal_followup_is_recovered_without_recreating_task(env,status):
    from beta.evaluation_checkpoint import save, recover_pending
    from beta.domain import TripNeeds
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        put(db,'session',{'trip_id':trip.id},id='session')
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
