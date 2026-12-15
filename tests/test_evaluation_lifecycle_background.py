import asyncio,json
import pytest
from sqlalchemy import select
from beta.db import Job,Record,put
from beta.evaluation import evaluate
from beta.catalog_release import compile_catalog_release,default_configuration
from test_boundaries import env


def start(env,monkeypatch,case):
    monkeypatch.setattr('beta.evaluation.load_suite',lambda:[case])
    with env[1]() as db:
        cfg=default_configuration('test');cfg['provider']='test'
        release=put(db,'release',compile_catalog_release(cfg,{},trial=True))
        job=Job(kind='evaluation',status='running',dedup_key='lifecycle',owner=release.id,
            payload={'release_id':release.id,'critical_repeats':1})
        db.add(job);db.commit();return job.id


def verdict():
    return {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':[],'explanation':'test'})}


def test_summary_runs_before_window_drops_old_turns(env,monkeypatch):
    case={'id':'long','mode':'sales','turns':['Message '+str(i) for i in range(21)],
          'turn_times':['2026-11-28T12:%02d:00+08:00'%i for i in range(21)],
          'run_background':True,'rubric':'continuity','held_out':False}
    jid=start(env,monkeypatch,case);summaries=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict()
            elif system.startswith('将对话整理'):
                payload=json.loads(messages[0]['content']);events=payload['recent_events']
                summaries.append(len(events))
                yield {'type':'text','text':json.dumps({'summary':'EARLY_NEED_PRESERVED','event_ids':[events[0]['id']]})}
            else:
                if messages[-1]['content'].endswith('Message 20'):
                    assert 'EARLY_NEED_PRESERVED' in system
                yield {'type':'text','text':'Answer'}
    asyncio.run(evaluate(env[1],jid,Model))
    assert summaries==[20]  # Advisor prose is excluded from the customer-history summary.
    with env[1]() as db:
        assert db.get(Job,jid).status=='completed'
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert sum('input' in t for t in result['dialogue'])==21
        assert sum(t.get('background_task',{}).get('kind')=='summary' for t in result['dialogue'])==1


@pytest.mark.parametrize('schedule',[{'due_at':'2026-11-28T12:05:00+08:00'},{'timing':'after_response'}])
def test_model_created_followup_runs_in_historical_gap_not_after_all_turns(env,monkeypatch,schedule):
    case={'id':'gap','mode':'sales','turns':['Hello','I returned'],
          'turn_times':['2026-11-28T12:00:00+08:00','2026-11-28T13:00:00+08:00'],
          'run_background':True,'rubric':'continuity','held_out':False}
    jid=start(env,monkeypatch,case)
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            content=messages[-1]['content']
            if 'system_scheduler' in content:
                from beta.business_clock import business_now
                assert business_now().isoformat()=='2026-11-28T12:05:00+08:00'
                yield {'type':'text','text':'A useful followup'}
            elif content.endswith('Hello'):
                yield {'type':'tool','id':'later','name':'schedule_followup',
                       'arguments':json.dumps({'purpose':'value_followup',**schedule})}
            else:yield {'type':'text','text':'Welcome'}
    asyncio.run(evaluate(env[1],jid,Model))
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert not result['failure']
        assert result['dialogue'][1]['background_task']['kind']=='followup'
        assert result['dialogue'][1]['output']=='A useful followup'
        assert result['dialogue'][2]['input']=='I returned'


def test_handoff_retains_remaining_customer_sequence_without_stealing_control(env,monkeypatch):
    case={'id':'human','mode':'sales','turns':['Please transfer','Another question','Still here'],
          'turn_times':['2026-11-28T12:00:00+08:00','2026-11-28T13:00:00+08:00','2026-11-28T14:00:00+08:00'],
          'run_background':True,'rubric':'respect human control','held_out':False}
    jid=start(env,monkeypatch,case);calls=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            calls.append(1)
            yield {'type':'tool','id':'handoff','name':'handoff',
                   'arguments':json.dumps({'basis':'customer_transfer','source_id':messages[-1]['content'].split('event_id=')[1].split(']')[0],
                                           'quote':'Please transfer','reason':'guest request','customer_message':'An advisor can help with that.'})}
    asyncio.run(evaluate(env[1],jid,Model))
    assert calls==[1]
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert result['customer_turns_recorded']==result['customer_turns_expected']==3
        assert result['awaiting_human_turns']==2
        assert not result['failure']
        assert all(t['output']=='' for t in result['dialogue'][1:])


def test_pause_between_turns_resumes_without_repaying_completed_turn(env,monkeypatch):
    case={'id':'pause','mode':'sales','turns':['First','Second'],
          'turn_times':['2026-11-28T12:00:00+08:00','2026-11-28T12:01:00+08:00'],
          'run_background':True,'rubric':'continuity','held_out':False}
    jid=start(env,monkeypatch,case);calls=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            calls.append(messages[-1]['content'])
            if len(calls)==1:
                with env[1]() as db:
                    db.get(Job,jid).status='paused';db.commit()
            yield {'type':'text','text':'Acknowledged'}
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==1
    with env[1]() as db:
        checkpoint=db.scalar(select(Record).where(Record.kind=='evaluation_checkpoint',Record.owner==jid))
        assert len(checkpoint.payload['dialogue'])==1 and checkpoint.payload['pending'] is None
        db.get(Job,jid).status='running';db.commit()
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==2 and calls[1].endswith('Second')
    with env[1]() as db:assert db.get(Job,jid).status=='completed'


def test_failed_silence_attempt_is_retained_without_losing_next_customer(env,monkeypatch):
    case={'id':'background-failure','mode':'sales','turns':['Hello','Please keep talking here'],
          'turn_times':['2026-11-28T12:00:00+08:00','2026-11-28T13:00:00+08:00'],
          'run_background':True,'rubric':'Report the failed timer and continue the customer lifecycle','held_out':False}
    jid=start(env,monkeypatch,case);attempts=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            content=messages[-1]['content']
            if 'system_scheduler' in content:
                attempts.append('failed_timer')
                raise ValueError('Tool round limit reached; task incomplete')
            if content.endswith('Hello'):
                yield {'type':'tool','id':'later','name':'schedule_followup',
                       'arguments':json.dumps({'purpose':'value_followup','due_at':'2026-11-28T12:05:00+08:00'})}
            else:yield {'type':'text','text':'We can continue here'}
    asyncio.run(evaluate(env[1],jid,Model))
    assert attempts==['failed_timer']  # No automatic retry or invented successful followup.
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        event=next(t for t in result['dialogue'] if 'background_task' in t)
        assert event['job_status']=='failed' and 'Tool round limit' in event['error']
        assert event['output']==''
        assert result['dialogue'][-1]['input']=='Please keep talking here'
        assert result['dialogue'][-1]['output']=='We can continue here'
        assert not db.scalar(select(Job.id).where(Job.status=='running',Job.kind=='followup'))
