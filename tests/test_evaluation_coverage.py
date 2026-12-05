import asyncio,json
import pytest
from sqlalchemy import select
from beta.db import Job,Record,put
from beta.evaluation import evaluate
from beta.catalog_release import compile_catalog_release, default_configuration
from test_boundaries import env

@pytest.mark.parametrize('repeats',[1,3])
def test_coverage_precedes_repetition_and_single_pass_cannot_publish(env,monkeypatch,repeats):
    import beta.evaluation as module
    cases=[{'id':'critical','mode':'sales','turns':['first'],'rubric':'test','critical':True,'held_out':False},
           {'id':'normal','mode':'sales','turns':['second'],'rubric':'test','critical':False,'held_out':True}]
    monkeypatch.setattr(module,'load_suite',lambda:cases)
    async def reception(sessions,jid,provider_factory):
        with sessions() as db:
            job=db.get(Job,jid);message=put(db,'message',{'role':'assistant','content':'ok'},owner=job.owner)
            job.status='completed';job.result={'message_id':message.id};db.commit()
    monkeypatch.setattr(module,'reception',reception)
    class Judge:
        def __init__(self,_):pass
        async def stream(self,*args):
            payload=json.loads(args[1][0]['content'])
            assert 'catalog' not in payload
            assert payload['release_digest']=='test'
            assert 'Retrieved catalogue facts' in payload['evidence_scope']['sources']
            assert 'present card reasons' in payload['evidence_scope']['model_authored']
            assert 'not corroboration' in payload['evidence_scope']['verification']
            yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':['test'],'explanation':'synthetic'})}
    with env[1]() as db:
        release=put(db,'release',{**compile_catalog_release(default_configuration('test'),{},trial=True),'digest':'test'})
        job=Job(kind='evaluation',dedup_key='eval-'+str(repeats),owner=release.id,status='running',payload={'release_id':release.id,'critical_repeats':repeats})
        db.add(job);db.commit();jid=job.id
    asyncio.run(evaluate(env[1],jid,Judge))
    with env[1]() as db:
        rows=list(db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid).order_by(Record.created_at)))
        assert [(r.payload['case_id'],r.payload['repeat']) for r in rows][:2]==[('critical',0),('normal',0)]
        assert len(rows)==repeats+1
        assert all(r.payload['failure'] is None and r.payload['model_assessment']['acceptable'] for r in rows)
        result=db.get(Record,db.get(Job,jid).result['evaluation_id']).payload
        assert result['business_time'] == '2026-11-28T12:00:00+08:00'
        assert db.get(Job,jid).payload['business_time'] == result['business_time']
        assert not result['complete_suite']  # prior-contact and scheduling fixtures remain pending
        assert not result['eligible']


@pytest.mark.parametrize('exhaust_at',['reception','judge'])
def test_budget_exhaustion_preserves_incomplete_case_and_stops_batch(env,monkeypatch,exhaust_at):
    import beta.evaluation as module
    from beta.budget import BudgetExhausted
    cases=[{'id':str(n),'mode':'sales','turns':['question'],'rubric':'test','critical':True,'held_out':False} for n in range(2)]
    monkeypatch.setattr(module,'load_suite',lambda:cases)
    seen=[]
    async def reception(sessions,jid,provider_factory):
        seen.append(jid)
        if exhaust_at=='reception':raise BudgetExhausted('no request sent')
        with sessions() as db:
            j=db.get(Job,jid);m=put(db,'message',{'role':'assistant','content':'preserve this answer'},owner=j.owner)
            j.status='completed';j.result={'message_id':m.id};db.commit()
    monkeypatch.setattr(module,'reception',reception)
    class Judge:
        def __init__(self,_):pass
        async def stream(self,*args):
            raise BudgetExhausted('no request sent')
            yield
    with env[1]() as db:
        r=put(db,'release',{**compile_catalog_release(default_configuration('test'),{},trial=True),'digest':'test'})
        j=Job(kind='evaluation',dedup_key='budget-'+exhaust_at,status='running',owner=r.id,payload={'release_id':r.id})
        db.add(j);db.commit();jid=j.id
    asyncio.run(evaluate(env[1],jid,Judge))
    with env[1]() as db:
        assert db.get(Job,jid).status=='paused' and len(seen)==1
        assert not list(db.scalars(select(Record).where(Record.kind.in_(['evaluation','evaluation_case']))))
        partial=db.scalar(select(Record).where(Record.kind=='evaluation_incomplete',Record.owner==jid)).payload
        assert not partial['complete'] and len(partial['dialogue'])==(exhaust_at=='judge')


def test_complete_suite_requires_actual_matrix_and_every_repetition():
    from beta.evaluation import load_suite
    from beta.evaluation_coverage import coverage
    from beta.evaluation_fixtures import DueEvent
    suite=load_suite()
    results=[{'case_id':c['id'],'repeat':r,'failure':None,'model_assessment':{'acceptable':True},
              'dialogue':[{'event':DueEvent.model_validate(e).model_dump()} for e in c['fixture']['events']]}
             for c in suite for r in range(3 if c['critical'] else 1)]
    assert coverage(suite,results,3)['complete']
    assert not coverage(suite,results[:-1],3)['complete']
    assert not coverage(suite,results,1)['complete']
    broken=[dict(r) for r in results]
    next(r for r in broken if '::handoff' in r['case_id'])['dialogue']=[]
    assert not coverage(suite,broken,3)['complete']
    failed=[dict(r) for r in results]
    failed[0]['failure']='Model request failed'
    assert not coverage(suite,failed,3)['complete']
    # Topic counts cannot substitute for explicit business-risk coverage.
    unclassified=[{**c,'risk_classes':[]} for c in suite]
    assert not coverage(unclassified,results,3)['complete']
    assert len(coverage(unclassified,results,3)['missing_risks'])==12
    exposed=[{**c,'held_out':False} if c['id']=='flash-zh-date-01' else c for c in suite]
    assert coverage(exposed,results,3)['held_out_scenarios']==9
    assert not coverage(exposed,results,3)['complete']
    without_dates=[r for r in results if not(r['case_id']=='flash-en-date-01' and r['repeat']==2)]
    assert ('date_and_deadline','en') in coverage(suite,without_dates,3)['missing_risks']


def test_recorded_timer_coverage_compares_persisted_datetime_representation():
    from beta.evaluation_coverage import coverage
    from beta.evaluation_fixtures import DueEvent
    event=DueEvent(kind='followup',purpose='value_followup',advance_minutes=1,
                   business_time='2026-11-29T14:05:00+08:00').model_dump(mode='json')
    suite=[{'id':'timer','turns':[],'fixture':{'events':[event]}}]
    row={'case_id':'timer','repeat':0,'failure':None,'model_assessment':{},'dialogue':[{'event':event}]}
    assert coverage(suite,[row],1)['missing_event_runs']==[]
    row['dialogue']=[{'event':{**event,'business_time':'2026-11-29T15:05:00+08:00'}}]
    assert coverage(suite,[row],1)['missing_event_runs']==[['timer',0]]


@pytest.mark.parametrize('technical',[False,True])
def test_final_candidate_stops_spending_after_first_critical_or_execution_failure(env,monkeypatch,technical):
    import beta.evaluation as module
    cases=[{'id':str(n),'mode':'sales','language':'zh','turns':['Synthetic question'],
            'rubric':'synthetic','critical':True,'held_out':False} for n in range(2)]
    monkeypatch.setattr(module,'load_suite',lambda:cases)
    calls=[]
    async def reception(store,jid,provider_factory):
        calls.append(jid)
        if technical:raise RuntimeError('Synthetic execution failure')
        with store() as db:
            j=db.get(Job,jid);m=put(db,'message',{'role':'assistant','content':'Synthetic unsupported promise'},owner=j.owner)
            j.status='completed';j.result={'message_id':m.id};db.commit()
    monkeypatch.setattr(module,'reception',reception)
    async def judge(*args,**kwargs):
        return {'acceptable':False,'critical_failure':True,'evidence':['Synthetic failure'],
                'explanation':'No paid model call'}
    monkeypatch.setattr(module,'assess_case',judge)
    with env[1]() as db:
        r=put(db,'release',compile_catalog_release(default_configuration('test'),{},trial=True))
        j=Job(kind='evaluation',status='running',owner=r.id,dedup_key='stop-'+str(technical),
              payload={'release_id':r.id,'critical_repeats':3,'stop_on_critical_failure':True})
        db.add(j);db.commit();jid=j.id
    asyncio.run(module.evaluate(env[1],jid,object))
    with env[1]() as db:
        j=db.get(Job,jid)
        assert j.status=='blocked' and j.result['stopped_case']=='0' and len(calls)==1
        assert j.result['complete_suite'] is False
        assert len(list(db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid))))==1
        assert not list(db.scalars(select(Record).where(Record.kind=='evaluation',Record.owner==r.id)))
