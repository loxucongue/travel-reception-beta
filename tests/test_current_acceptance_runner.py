import argparse
import asyncio
import json
import pytest
from sqlalchemy import select
from beta.catalog import Catalog,Entity
from beta.db import Base,Job,Record,factory,put
from scripts import tibet_acceptance as runner


@pytest.fixture
def setup(tmp_path,monkeypatch):
    graph=Catalog(entities=[Entity(id=id,kind='route',names={'zh':id},status=status,
        source_version='synthetic',evidence=[{'source_id':'synthetic','source_kind':'business_document'}])
        for id,status in [('route-a','approved'),('route-b','approved'),('retired-route','retired')]])
    monkeypatch.setattr(runner,'ROOT',tmp_path)
    monkeypatch.setattr(runner,'load_suite',lambda:[{'id':'core','base_id':'core','language':'en',
        'mode':'platform','turns':['Synthetic test'],'rubric':'synthetic','critical':True,'held_out':True}])
    monkeypatch.setattr(runner,'fingerprint',lambda:{'files':{},'sha256':'frozen-test'})
    monkeypatch.setattr('scripts.lifecycle_catalog.lifecycle_catalog',lambda:(graph,{'synthetic':True}))
    (tmp_path/'private').mkdir()
    engine,sessions=factory('sqlite:///'+str(tmp_path/'private/real-acceptance.db'))
    Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'authorizations':[{'id':'synthetic'}],
            'limit_cny':10,'reserved_cny':0},id='model-budget');db.commit()
    budget_file=tmp_path/'budget.json'
    budget_file.write_text(json.dumps({'authorization':{'id':'test-authorized'},'task_stop_at_reserved_cny':5}))
    calls=[]
    def environment():
        calls.append('environment')
        monkeypatch.setenv('MODEL_PROFILES',json.dumps({'flash':{'model':'deepseek-flash','protocol':'openai',
            'base_url':'https://mock.invalid','thinking':'disabled'}}))
        return sessions
    monkeypatch.setattr('scripts.rehearsal_environment.environment',environment)
    async def evaluate(store,jid):
        import beta.evaluation as module
        cases=module.load_suite()
        expected=set(args.case) if getattr(args,'case',None) else {'core','current-route-route-a','current-route-route-b'}
        assert {c['id'] for c in cases}==expected
        with store() as db:
            job=db.get(Job,jid);release=db.get(Record,job.payload['release_id'])
            assert release.payload['model_spec']['model']=='deepseek-flash'
            assert job.payload['critical_repeats']==3
            calls.append(jid);job.status='paused';job.result={'synthetic_pause':True};db.commit()
    monkeypatch.setattr('beta.evaluation.evaluate',evaluate)
    args=argparse.Namespace(run=False,resume=None,thinking='disabled',judge_thinking='disabled',temperature=None,budget_file=budget_file)
    yield tmp_path,sessions,calls,args,graph
    engine.dispose()


def test_dry_run_uses_current_routes_without_credentials_or_paid_jobs(setup):
    root,sessions,calls,args,graph=setup
    asyncio.run(runner.run(args))
    manifest=json.loads((root/'private/final-flash-acceptance/plan.json').read_text())
    assert manifest['route_ids']==['route-a','route-b'] and manifest['runs']==5
    assert manifest['independent_scenarios']==3 and calls==[]
    with sessions() as db:assert not list(db.scalars(select(Job)))


def test_insufficient_task_budget_stops_before_loading_credentials(setup):
    root,sessions,calls,args,_=setup
    with sessions() as db:
        b=db.get(Record,'model-budget');b.payload={**b.payload,'reserved_cny':4.8};db.commit()
    args.run=True
    with pytest.raises(ValueError,match='Insufficient authorized balance'):asyncio.run(runner.run(args))
    assert calls==[]
    with sessions() as db:
        assert db.get(Record,'model-budget').payload['reserved_cny']==4.8
        assert not list(db.scalars(select(Job)))


def test_resume_preserves_candidate_and_rejects_changed_runtime(setup,monkeypatch):
    root,sessions,calls,args,_=setup
    args.run=True;asyncio.run(runner.run(args));jid=calls[-1]
    with sessions() as db:rid=db.get(Job,jid).payload['release_id']
    args.run=False;args.resume=jid;asyncio.run(runner.run(args))
    with sessions() as db:
        assert db.get(Job,jid).payload['release_id']==rid
        assert len(list(db.scalars(select(Record).where(Record.kind=='release'))))==1
    prior=calls.count(jid)
    monkeypatch.setattr(runner,'fingerprint',lambda:{'files':{},'sha256':'changed'})
    with pytest.raises(ValueError,match='matrix changed'):asyncio.run(runner.run(args))
    assert calls.count(jid)==prior


def test_running_evaluation_prevents_competing_batch(setup):
    _,sessions,calls,args,_=setup
    with sessions() as db:
        db.add(Job(kind='evaluation',status='running',owner='synthetic-other',dedup_key='other',payload={}));db.commit()
    args.run=True
    with pytest.raises(ValueError,match='Another evaluation'):asyncio.run(runner.run(args))
    assert calls==['environment']


def test_diagnostic_subset_and_round_policy_are_frozen(setup):
    root,sessions,calls,args,_=setup
    args.run=True;args.case=['core'];args.max_rounds=1;args.budget_closing_response=True
    asyncio.run(runner.run(args));jid=calls[-1]
    receipt=json.loads((root/f'private/final-flash-acceptance/{jid}.json').read_text())
    assert receipt['scope']=='diagnostic_subset' and receipt['independent_scenarios']==1
    assert receipt['runs']==3
    assert receipt['execution_policy']['max_rounds']==1
    with sessions() as db:
        release=db.get(Record,db.get(Job,jid).payload['release_id'])
        assert release.payload['config']['policy']==receipt['execution_policy']
    args.run=False;args.resume=jid;args.budget_closing_response=False
    with pytest.raises(ValueError,match='matrix changed'):asyncio.run(runner.run(args))
    assert runner.default_configuration('test')['policy']['budget_closing_response'] is False


def test_unknown_subset_stops_before_credentials(setup):
    _,_,calls,args,_=setup
    args.run=True;args.case=['misspelled']
    with pytest.raises(ValueError,match='Unknown diagnostic'):asyncio.run(runner.run(args))
    assert calls==[]
