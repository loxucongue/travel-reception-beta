import asyncio
import json

import pytest
from sqlalchemy import select

from beta.db import Base,Job,Record,factory,public,put
from beta.learning import learn,check_candidate
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.memory import summarize


@pytest.fixture
def store(tmp_path):
    e,s=factory('sqlite:///'+str(tmp_path/'learn.db'));Base.metadata.create_all(e);return s


@pytest.mark.parametrize('category,change',[('fact','knowledge'),('communication','skill'),('context','developer_task'),
    ('retrieval','skill'),('planning','skill'),('retrieval','developer_task'),('execution','developer_task'),('display','developer_task')])
def test_learning_routes_to_reviewable_changes(store,category,change):
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('c'),{'entities':[{'id':'r','kind':'route','names':{'zh':'西藏'},'evidence':[{'source_id':'source','source_kind':'business_document'}],'source_version':'v1','status':'approved'}]}))
        session=put(db,'session',{'mode':'sales','release_id':release.id})
        message=put(db,'message',{'role':'user','content':'这里是否含早餐？'},owner=session.id)
        answer=put(db,'message',{'role':'assistant','content':'Unverified breakfast answer'},owner=session.id)
        a=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'missing evidence','expected':'explain source','scope':['西藏'],'route_ids':['r'],
            'snapshot':{'release':public(release),'session':public(session),'events':[public(message),public(answer)]}})
        j=Job(kind='learning',dedup_key='learn',owner=a.id,status='running',payload={});db.add(j);db.commit();jid=j.id;mid=message.id
    class Fake:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield {'type':'text','text':json.dumps({'category':category,'title':'test candidate','explanation':'test only','change_type':change,
                'proposed_text':'Only use product-specific breakfast evidence','source_event_ids':[mid],'scope':['西藏'],'route_ids':['r'] if change=='knowledge' else [],'uncertainties':[],
                'validation_variants':[{'kind':'paraphrase','turns':['早餐要另付吗？'],'rubric':'核对当前产品'},
                    {'kind':'counterexample','turns':['其他线路也是这样吗？'],'rubric':'不能跨线路套用'}]})}
    asyncio.run(learn(store,jid,Fake))
    with store() as db:
        j=db.get(Job,jid);assert j.status=='completed'
        candidate=db.get(Record,j.result['candidate_id'])
        assert candidate.payload['status']=='awaiting_evaluation'
        check=db.scalar(select(Job).where(Job.kind=='candidate_check'))
        check.status='running';db.commit();checkid=check.id;cid=candidate.id
    check_candidate(store,checkid)
    with store() as db:
        c=db.get(Record,cid)
        assert c.payload['checks']['eligible'] is False
        if change=='developer_task':
            assert c.payload['status']=='review_required'
            assert not c.payload.get('trial_release_id')
        else:
            assert db.get(Record,c.payload['trial_release_id']).payload['trial_only']
            assert len(list(db.scalars(select(Job).where(Job.kind=='evaluation'))))==2
        assert not db.scalar(select(Record).where(Record.kind=='deployment'))


@pytest.mark.parametrize('change', ['knowledge','skill'])
def test_generated_candidate_runs_original_and_variants_on_both_versions(store,monkeypatch,change):
    # Small suite proves orchestration only; it must never qualify for release.
    from beta.evaluation import evaluate
    from beta.learning import Improvement
    from test_catalog_learning import base,proposal
    monkeypatch.setattr('beta.evaluation.load_suite',lambda:[])
    with store() as db:
        release=put(db,'release',base())
        session=put(db,'session',{'mode':'sales','release_id':release.id})
        question=put(db,'message',{'role':'user','content':'Breakfast included?'},owner=session.id)
        answer=put(db,'message',{'role':'assistant','content':'Unverified answer'},owner=session.id)
        a=put(db,'annotation',{'message_id':answer.id,'rating':'problem','reason':'Check product facts',
            'expected':'Use correct evidence','scope':['西藏'],'route_ids':['r'],
            'snapshot':{'release':public(release),'session':public(session),'events':[public(question),public(answer)]}})
        p=proposal() if change=='knowledge' else proposal(category='communication',change_type='skill',route_ids=[],replaces_facts={})
        candidate=put(db,'candidate',{'annotation_id':a.id,'status':'awaiting_evaluation','proposal':p.model_dump(),
            'base_digest':release.payload['digest']},owner=a.id)
        job=Job(kind='candidate_check',dedup_key='check',owner=candidate.id,status='running',payload={})
        db.add(job);db.commit();jid=job.id;cid=candidate.id
    check_candidate(store,jid)
    with store() as db:
        jobs=list(db.scalars(select(Job).where(Job.kind=='evaluation')))
        assert len(jobs)==2
        for job in jobs:job.status='running'
        db.commit();ids=[job.id for job in jobs]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,*args):
            text=json.dumps({'acceptable':True,'critical_failure':False,'evidence':['Synthetic orchestration only'],
                'explanation':'Not a real quality judgement'}) if system.startswith('评估接待演练') else 'Check the relevant product details.'
            yield {'type':'text','text':text}
    for id in ids:asyncio.run(evaluate(store,id,Model))
    with store() as db:
        results=list(db.scalars(select(Record).where(Record.kind=='evaluation')))
        assert len(results)==2
        for result in results:
            p=result.payload
            assert not p['eligible'] and not p['complete_suite']
            assert p['candidate_id']==cid and len(p['cases'])==9
            assert all(not case['failure'] and case['dialogue'] for case in p['cases'])
            assert {c['case_id'] for c in p['cases']}=={'annotated-original','candidate-paraphrase-0','candidate-counterexample-1'}
            assert all(not c['held_out'] for c in p['cases'])


def test_late_summary_cannot_overwrite_correction(store):
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('catalog'), {}))
        session=put(db,'session',{'release_id':release.id,'mode':'sales','needs':{'party':2}})
        message=put(db,'message',{'role':'user','content':'two people'},owner=session.id)
        j=Job(kind='summary',dedup_key='summary',owner=session.id,status='running',payload={'revision':session.revision});db.add(j);db.commit()
        jid,sid,mid=j.id,session.id,message.id
    class Fake:
        def __init__(self,_):pass
        async def stream(self,*args):
            with store() as db:
                s=db.get(Record,sid);s.revision+=1;s.payload={**s.payload,'needs':{'party':3}};db.commit()
            yield {'type':'text','text':json.dumps({'summary':'two people','event_ids':[mid]})}
    asyncio.run(summarize(store,jid,Fake))
    with store() as db:
        s=db.get(Record,sid)
        assert s.payload['needs']['party']==3 and 'summary' not in s.payload
        assert db.get(Job,jid).status=='cancelled'


def test_summary_repairs_invalid_source_once(store):
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('catalog'), {}))
        session=put(db,'session',{'release_id':release.id,'needs':{}})
        message=put(db,'message',{'role':'user','content':'two people'},owner=session.id)
        job=Job(kind='summary',dedup_key='source-repair',owner=session.id,status='running',payload={'revision':session.revision})
        db.add(job);db.commit();jid,sid,mid=job.id,session.id,message.id
    class Fake:
        calls=0
        main_profile={'model':'test-main','protocol':'openai','thinking':'enabled'}
        def __init__(self,_):self.cfg=Fake.main_profile
        async def stream(self,*args):
            assert self.cfg['thinking']=='disabled'
            assert Fake.main_profile['thinking']=='enabled'
            Fake.calls+=1
            yield {'type':'text','text':json.dumps({'summary':'two people','event_ids':['invented'] if Fake.calls==1 else [mid]})}
    asyncio.run(summarize(store,jid,Fake))
    with store() as db:
        assert db.get(Job,jid).status=='completed'
        assert db.get(Record,sid).payload['summary']['event_ids']==[mid]
        assert Fake.calls==2
        assert db.get(Job,jid).result['task_model_spec']['thinking']=='disabled'


def test_customer_summary_excludes_advisor_inventions_and_cannot_cite_them(store):
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('catalog'), {}))
        session=put(db,'session',{'release_id':release.id})
        customer=put(db,'message',{'role':'user','content':'2 to 3 guests; dates undecided'},owner=session.id)
        advisor=put(db,'message',{'role':'assistant','content':'Confirmed three guests on June 23'},owner=session.id)
        job=Job(kind='summary',dedup_key='customer-only',owner=session.id,status='running',payload={'revision':session.revision})
        db.add(job);db.commit();jid,sid,mid,aid=job.id,session.id,customer.id,advisor.id
    class Fake:
        calls=0
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            payload=json.loads(messages[0]['content'])
            if 'assistant_events' in payload:
                assert all(e['role']=='assistant' for e in payload['assistant_events'])
                assert '2 to 3 guests' not in json.dumps(payload)
                yield {'type':'text','text':json.dumps({'contact_quotes':[]})}
                return
            assert all(e['role']=='user' for e in payload['recent_events'])
            assert 'June 23' not in json.dumps(payload)
            Fake.calls+=1
            yield {'type':'text','text':json.dumps({'summary':'2 to 3 guests; dates undecided',
                'event_ids':[aid if Fake.calls==1 else mid]})}
    asyncio.run(summarize(store,jid,Fake))
    assert Fake.calls==2
    with store() as db:
        summary=db.get(Record,sid).payload['summary']
        assert summary['event_ids']==[mid] and summary['summary_scope']=='customer_events_only'


def test_learning_test_variants_cannot_contain_scripted_answers():
    from beta.learning import Variant
    with pytest.raises(ValueError):
        Variant(kind='paraphrase',turns=['User: hello\nAssistant: approved answer'],rubric='check independently')


def test_learning_context_distinguishes_source_answer_and_future():
    from copy import deepcopy
    from beta.learning import learning_context,validate_improvement,Improvement
    config=default_configuration('c')
    base=compile_catalog_release(config,{'entities':[{'id':'r','kind':'route','names':{'zh':'西藏'},
        'evidence':[{'source_id':'doc','source_kind':'business_document'}],'source_version':'v1','status':'approved'}]})
    events=[{'id':'u','kind':'message','data':{'role':'user','content':'Breakfast?'}},
            {'id':'a','kind':'message','data':{'role':'assistant','content':'No breakfast'}},
            {'id':'future','kind':'message','data':{'role':'user','content':'Later correction'}}]
    data={'message_id':'a','rating':'problem','reason':'Wrong answer','expected':'Use existing record',
          'scope':[],'route_ids':['r'],'snapshot':{'release':{'data':base},
              'session':{'data':{'mode':'platform'}},'events':events}}
    original=deepcopy(data);context=learning_context(data)
    assert context['target_response']['id']=='a'
    assert [e['id'] for e in context['preceding_events']]==['u']
    assert context['product_records'][0]['id']=='r'
    assert context['effective_service_mode']['proactive_contact'] is False
    assert context['evidence_boundary']['later_events_excluded']==1
    assert data==original
    proposal=Improvement(category='fact',title='case',explanation='source already correct',
        change_type='case',proposed_text='Read the applicable inclusion record',source_event_ids=['future'],
        scope=[],route_ids=['r'],uncertainties=[],validation_variants=[
            {'kind':'paraphrase','turns':['Meals?'],'rubric':'check source'},
            {'kind':'counterexample','turns':['Other route?'],'rubric':'respect scope'}])
    with pytest.raises(ValueError,match='source_event_ids'):validate_improvement(proposal,data)


def test_failed_learning_preserves_model_attempts_without_applying_candidate(store):
    from beta.structured import StructuredOutputError
    with store() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('c'),{}))
        a=put(db,'annotation',{'message_id':'a','rating':'problem','reason':'test','expected':'test',
            'scope':[],'route_ids':[],'snapshot':{'release':public(release),'session':{'data':{'mode':'sales'}},
                'events':[{'id':'a','kind':'message','data':{'role':'assistant','content':'answer'}}]}})
        job=Job(kind='learning',owner=a.id,status='running',dedup_key='invalid-learning',payload={})
        db.add(job);db.commit();jid=job.id;aid=a.id
    class Fake:
        def __init__(self,_):pass
        async def stream(self,*_):yield {'type':'text','text':'{"not_a_candidate":true}'}
    with pytest.raises(StructuredOutputError):asyncio.run(learn(store,jid,Fake))
    with store() as db:
        failure=db.scalar(select(Record).where(Record.kind=='learning_failure',Record.owner==aid))
        assert len(failure.payload['attempts'])==2
        assert failure.payload['attempts'][0]['output']=='{"not_a_candidate":true}'
        assert not db.scalar(select(Record).where(Record.kind=='candidate'))
        assert not db.scalar(select(Job).where(Job.kind=='candidate_check'))


def test_summary_scheduling_is_bounded_deduplicated_and_evaluation_isolated(store):
    from beta.memory import queue_summary
    with store() as db:
        s=put(db,'session',{'evaluation':'evaluation-test'})
        for i in range(39):put(db,'message',{'role':'user','content':str(i)},owner=s.id)
        queue_summary(db,s)
        assert not list(db.scalars(select(Job).where(Job.kind=='summary')))
        put(db,'message',{'role':'assistant','content':'response'},owner=s.id)
        queue_summary(db,s);db.flush();queue_summary(db,s);db.flush()
        jobs=list(db.scalars(select(Job).where(Job.kind=='summary')))
        assert len(jobs)==1 and jobs[0].status=='evaluation_pending'
        jobs[0].status='completed'
        s.payload={**s.payload,'summary':{'message_count':40}};s.revision+=1
        queue_summary(db,s)
        assert len(list(db.scalars(select(Job).where(Job.kind=='summary'))))==1
