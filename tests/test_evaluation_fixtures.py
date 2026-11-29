import asyncio
import json
import pytest
from sqlalchemy import select
from beta.db import Job, Record, put
from beta.catalog import Catalog
from beta.catalog_release import default_configuration, compile_catalog_release
from beta.evaluation import evaluate, load_suite
from beta.evaluation_fixtures import install_fixture
from test_boundaries import env


def test_frozen_suite_has_explicit_preconditions():
    suite=load_suite()
    assert len(suite)==40
    for case in suite:
        assert 'fixture' in case
    for lang in ['zh','en']:
        contact=next(c for c in suite if c['id']==f'tibet-{lang}-16')
        assert contact['fixture']['history'][1]['role']=='user'
        assert contact['fixture']['communication'][0]['value']=='provided'
        due=next(c for c in suite if c['id']==f'tibet-{lang}-20')
        assert due['fixture']['events'][0]['kind']=='followup'


def test_fixture_rejects_assistant_as_customer_consent(env):
    with env[1]() as db:
        session=put(db,'session',{})
        with pytest.raises(ValueError,match='customer message'):
            install_fixture(db,session,{'history':[{'role':'assistant','content':'You agree'}],
                'communication':[{'field':'proactive_permission','value':'allowed','history_index':0}]})


@pytest.mark.parametrize('purpose', ['value_followup', 'contact_invitation'])
def test_full_loop_uses_history_then_due_event_without_new_customer_message(env,monkeypatch,purpose):
    import beta.evaluation as module
    scene={'id':'fixture-integration','mode':'sales','turns':['Thanks'], 'rubric':'wait appropriately',
           'critical':False,'held_out':False,'fixture':{
               'history':[{'role':'assistant','content':'Can you share a contact?'},
                          {'role':'user','content':'Here is my test contact: example_test_only.'}],
               'communication':[{'field':'contact_status','value':'provided','history_index':1}],
               'events':[{'kind':'followup','purpose':purpose,'advance_minutes':10}]}}
    monkeypatch.setattr(module,'load_suite',lambda:[scene])
    seen=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':['wait'],'explanation':'fixture test'})}
                return
            text=json.dumps(messages,ensure_ascii=False)
            assert 'example_test_only' in text and 'provided' in text
            scheduled='Scheduled rehearsal evaluation' in text
            seen.append(scheduled)
            if scheduled:
                assert '2026-11-28T12:10:00+08:00' in text
                yield {'type':'tool','id':'wait','name':'wait','arguments':json.dumps({'reason':'No useful new material'})}
            else:
                yield {'type':'text','text':'You are welcome.'}
    with env[1]() as db:
        config=default_configuration('catalog');config['provider']='test'
        r=put(db,'release',compile_catalog_release(config,Catalog().model_dump(mode='json'),trial=True))
        j=Job(kind='evaluation',status='running',dedup_key='fixture',owner=r.id,payload={'release_id':r.id})
        db.add(j);db.commit();jid=j.id
    asyncio.run(evaluate(env[1],jid,Model))
    assert seen == ([False,True] if purpose=='value_followup' else [False])
    with env[1]() as db:
        case=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert case['failure'] is None
        if purpose=='value_followup':
            assert case['dialogue'][-1]['metrics']['action']=='wait'
        else:
            assert case['dialogue'][-1]['job_status']=='cancelled'
            assert case['dialogue'][-1]['metrics']['reason']=='contact_already_provided'
        messages=list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==case['session_id'])))
        assert sum(m.payload['role']=='user' for m in messages)==2
        assert sum(m.payload['role']=='assistant' for m in messages)==2
        assert not list(db.scalars(select(Job).where(Job.kind=='followup',Job.status.in_(['queued','scheduled']))))
