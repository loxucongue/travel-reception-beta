import asyncio
import json
import sys

import pytest
from sqlalchemy import select

from beta.catalog import Catalog
from beta.db import Base,Job,factory
from scripts import run_lifecycle_population as runner


@pytest.fixture
def setup(tmp_path,monkeypatch):
    monkeypatch.setattr(runner,'ROOT',tmp_path)
    monkeypatch.setattr(runner,'runtime_fingerprint',lambda:{'sha256':'fixed-synthetic'})
    monkeypatch.setattr(runner,'lifecycle_catalog',lambda:(Catalog(),{'synthetic':True}))
    (tmp_path/'replay-candidates-private.json').write_text(json.dumps({'inventory':{'count':1},'cases':[
        {'id':'source-a','source_conversation_id':11,'turns':['One','Correction'],
         'turn_times':['2026-12-01T12:00:00Z','2026-12-01T12:01:00Z'],
         'timeline':[{'timestamp':'2026-12-01T12:01:00Z'}]}]}))
    budget=tmp_path/'budget.json';budget.write_text(json.dumps({'task_stop_at_reserved_cny':10}))
    engine,sessions=factory('sqlite:///'+str(tmp_path/'isolated.db'));Base.metadata.create_all(engine)
    def environment():
        monkeypatch.setenv('MODEL_PROFILES',json.dumps({'flash':{'model':'deepseek-flash',
            'protocol':'openai','base_url':'https://mock.invalid','thinking':'disabled'}}))
        return sessions
    monkeypatch.setattr(runner,'environment',environment)
    calls=[]
    async def fake_evaluate(store,jid):
        assert runner.evaluation.load_suite()[0]['turns']==['One','Correction']
        calls.append(jid)
        with store() as db:
            job=db.get(Job,jid)
            assert job.payload['stop_on_critical_failure']
            job.status='paused';db.commit()
    monkeypatch.setattr(runner.evaluation,'evaluate',fake_evaluate)
    def run(*args):
        monkeypatch.setattr(sys,'argv',['population','--budget-file',str(budget),*args])
        asyncio.run(runner.main())
    yield tmp_path,sessions,calls,run
    engine.dispose()


def test_resume_only_paused_keeps_original_customer_tape_and_restores_loader(setup):
    root,sessions,calls,run=setup
    original=runner.evaluation.load_suite
    run('--run');jid=calls[-1];run('--resume',jid)
    assert calls==[jid,jid] and runner.evaluation.load_suite is original
    with sessions() as db:
        assert len(list(db.scalars(select(Job))))==1
        db.get(Job,jid).status='running';db.commit()
    with pytest.raises(ValueError,match='explicitly paused'):run('--resume',jid)
    assert calls==[jid,jid]


@pytest.mark.parametrize('change',['customer_tape','thinking','stored_release','repeat_policy','judge_profile','execution_policy'])
def test_resume_rejects_modified_frozen_inputs_or_settings(setup,change):
    root,sessions,calls,run=setup
    run('--run');jid=calls[-1]
    path=root/f'population-{jid}.json';receipt=json.loads(path.read_text())
    args=['--resume',jid]
    if change=='customer_tape':
        (root/receipt['suite_file']).write_text('[]')
    elif change=='thinking':args+=['--thinking','low']
    elif change=='execution_policy':args+=['--turn-timeout','180']
    elif change=='stored_release':
        receipt['release_digest']='changed';path.write_text(json.dumps(receipt))
    elif change=='judge_profile':
        receipt['judge_model_spec']['base_url']='https://changed.invalid';path.write_text(json.dumps(receipt))
    else:
        with sessions() as db:
            j=db.get(Job,jid);j.payload={**j.payload,'stop_on_critical_failure':False};db.commit()
    with pytest.raises(ValueError):run(*args)
    assert calls==[jid]
    with sessions() as db:assert db.get(Job,jid).status=='paused'


def test_existing_running_batch_blocks_new_population_batch(setup):
    _,sessions,calls,run=setup
    with sessions() as db:
        db.add(Job(kind='evaluation',status='running',owner='existing',dedup_key='existing',payload={}));db.commit()
    with pytest.raises(ValueError,match='Another evaluation'):run('--run')
    assert calls==[]


def test_explicit_reasoning_experiment_freezes_policy_and_keeps_budget(setup):
    root,sessions,calls,run=setup
    run('--run','--thinking','high','--max-output-tokens','8192','--turn-timeout','180')
    receipt=json.loads((root/f'population-{calls[-1]}.json').read_text())
    assert receipt['execution_policy']['max_output_tokens']==8192
    assert receipt['execution_policy']['timeout_seconds']==180
    assert receipt['task_ceiling']==10
    assert receipt['thinking']=='high'
    with pytest.raises(ValueError):run('--resume',calls[-1],'--thinking','high')


def test_closing_trial_is_frozen_and_does_not_change_default(setup):
    root,sessions,calls,run=setup
    run('--run','--budget-closing-response')
    receipt=json.loads((root/f'population-{calls[-1]}.json').read_text())
    assert receipt['execution_policy']['budget_closing_response'] is True
    assert receipt['task_ceiling']==10
    with pytest.raises(ValueError):run('--resume',calls[-1])
    assert runner.default_configuration('test')['policy']['budget_closing_response'] is False


@pytest.mark.parametrize('option,value',[('--max-output-tokens','999999'),('--turn-timeout','9999')])
def test_experiment_cannot_remove_execution_limits(setup,option,value):
    _,_,calls,run=setup
    with pytest.raises(ValueError):run('--run',option,value)
    assert calls==[]
