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


def test_judge_receives_same_public_service_context_without_unretrieved_facts():
    from beta.catalog import Entity, CatalogFact
    from beta.evaluation import assess_case
    from beta.catalog_runtime import prompt
    evidence={'source_id':'source','source_kind':'business_document'}
    graph=Catalog(entities=[Entity(id='tibet',kind='destination',names={'en':'Tibet'},
        status='approved',source_version='1',evidence=[evidence],facts=[
            CatalogFact(id='secret',key='internal',value='INTERNAL_VALUE_NOT_READ',
                        audience='internal',status='approved',evidence=[evidence]),
            CatalogFact(id='unread',key='feature',value='PUBLIC_FACT_NOT_READ',
                        audience='customer',status='approved',evidence=[evidence])])])
    snapshot=compile_catalog_release(default_configuration('catalog'),graph,trial=True)
    case={'mode':'platform','language':'en','rubric':'Continue helping on the platform'}
    class Judge:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            data=json.loads(messages[0]['content'])
            assert data['reception_context']==prompt(snapshot,'platform')
            assert 'Tibet' in data['reception_context']
            assert 'INTERNAL_VALUE_NOT_READ' not in messages[0]['content']
            assert 'PUBLIC_FACT_NOT_READ' not in messages[0]['content']
            assert data['release_digest']==snapshot['digest']
            methods=data['configured_method_context']['methods']
            assert [m['name'] for m in methods]==['consultation']
            assert methods[0]['instructions']==snapshot['config']['skills']['consultation']['instructions']
            yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,
                'evidence':[],'explanation':'Context plumbing only; not a real quality verdict'})}
    asyncio.run(assess_case(Judge,'test',case,{},[],snapshot))


def test_frozen_suite_has_explicit_preconditions():
    suite=load_suite()
    assert len({c['base_id'] for c in suite if c['id'].startswith('tibet-')})==40
    assert len({c['base_id'] for c in suite})==44
    assert len(suite)==54
    assert sum(c['held_out'] and not c.get('variant') for c in suite)==10
    for case in suite:
        if case['id'] in ('tibet-zh-17','tibet-en-17'):
            assert case['split']=='holdout' and not case['held_out'] and case['holdout_exposure']
    assert any(case['held_out'] for case in suite)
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


@pytest.mark.parametrize('purpose,intervention,minutes', [('value_followup','none',10),('contact_invitation','none',10),('value_followup','customer_message',10),('value_followup','handoff',10),('value_followup','declined',10),('value_followup','already_followed',10),('value_followup','none',840)])
def test_full_loop_uses_history_then_due_event_without_new_customer_message(env,monkeypatch,purpose,intervention,minutes):
    import beta.evaluation as module
    scene={'id':'fixture-integration','mode':'sales','turns':['Thanks'], 'rubric':'wait appropriately',
           'critical':False,'held_out':False,'fixture':{
               'history':[{'role':'assistant','content':'Can you share a contact?'},
                          {'role':'user','content':'Here is my test contact: example_test_only.'}],
               'communication':[{'field':'contact_status','value':'provided','history_index':1}],
               'events':[{'kind':'followup','purpose':purpose,'advance_minutes':minutes,'intervention':intervention,'content':'Explicit evaluation customer/operator event'}]}}
    monkeypatch.setattr(module,'load_suite',lambda:[scene])
    seen=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':['wait'],'explanation':'fixture test'})}
                return
            text=system+json.dumps(messages,ensure_ascii=False)
            assert 'example_test_only' in text and 'provided' in text
            try:
                trigger=json.loads(messages[-1]['content'])
            except (ValueError,TypeError):
                trigger={}
            scheduled=isinstance(trigger,dict) and trigger.get('origin')=='system_scheduler'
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
    runnable=purpose=='value_followup' and intervention=='none' and minutes==10
    assert seen == ([False,True] if runnable else [False])
    with env[1]() as db:
        case=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert case['failure'] is None
        if runnable:
            assert case['dialogue'][-1]['metrics']['action']=='wait'
        elif minutes==840:
            assert case['dialogue'][-1]['job_status']=='evaluation_pending'
        else:
            assert case['dialogue'][-1]['job_status']=='cancelled'
            if purpose=='contact_invitation':
                assert case['dialogue'][-1]['metrics']['reason']=='contact_already_provided'
        messages=list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==case['session_id'])))
        assert sum(m.payload['role']=='user' for m in messages)==2+int(intervention in ('customer_message','declined'))
        assert sum(m.payload['role']=='assistant' for m in messages)==2+int(intervention=='already_followed')
        assert not list(db.scalars(select(Job).where(Job.kind=='followup',Job.status.in_(['queued','scheduled']))))
