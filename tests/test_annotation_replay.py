from copy import deepcopy
import pytest
from beta.annotation_replay import annotated_case
from beta.evaluation_fixtures import install_fixture
from beta.db import put, Record
from beta.domain import TripNeeds
from test_boundaries import env


def message(id, role, content):
    return {'id':id, 'kind':'message', 'data':{'role':role, 'content':content}}


def change(id, kind, field, value, source, quote, topic=''):
    return {'id':id, 'kind':kind, 'data':{'field':field, 'topic':topic, 'after':{
        'value':value, 'state':'known', 'evidence':[{'source_id':source,
            'source_kind':'customer_event', 'quote':quote}]}}}


def annotation():
    return {'message_id':'target', 'reason':'missed correction', 'expected':'respect latest party size',
        'snapshot':{'session':{'data':{'mode':'sales'}}, 'events':[
            message('u1','user','Two people, stay on this platform'),
            change('c1','need_change','party_size',2,'u1','Two people'),
            change('c2','communication_change','channel_preference','current_platform','u1','stay on this platform'),
            message('a1','assistant','Would you prefer a slower pace?'),
            message('u2','user','Actually three people'),
            change('c3','need_change','party_size',3,'u2','three people'),
            message('target','assistant','Wrong answer for two'),
            message('future','user','Now four people'),
            change('c4','need_change','party_size',4,'future','four people')]}}


def test_exact_original_prefix_excludes_target_and_future_and_current_turn_mutation(env):
    case=annotated_case(annotation())
    assert case['turns']==['Actually three people']
    assert [m['content'] for m in case['fixture']['history']]==[
        'Two people, stay on this platform', 'Would you prefer a slower pace?']
    assert case['fixture']['replay_claims'][0]['value']==2
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id})
        install_fixture(db,session,case['fixture'])
        claim=trip.payload['party_size']
        source=db.get(Record,claim['evidence'][0]['source_id'])
        assert source.owner==session.id and source.id!='u1'
        assert claim['value']==2
        assert session.payload['communication']['channel_preference']['value']=='current_platform'


def scheduled_annotation():
    data=annotation()
    events=data['snapshot']['events']
    events.insert(6,message('answered','assistant','Three people noted.'))
    events.insert(7,{'id':'boundary','kind':'decision_start','data':{
        'job_id':'due','kind':'followup','purpose':'value_followup',
        'business_time':'2026-11-29T14:05:00+08:00','last_followup_at':None}})
    target=next(e for e in events if e['id']=='target')
    target['data'].update(job_id='due',decision_start_id='boundary')
    return data


def test_scheduled_annotation_preserves_answered_history_and_real_trigger():
    case=annotated_case(scheduled_annotation())
    assert case['turns']==[]
    assert case['fixture']['history'][-1]['content']=='Three people noted.'
    assert case['fixture']['replay_claims'][0]['value']==3
    event=case['fixture']['events'][0]
    assert event['purpose']=='value_followup'
    assert event['business_time']=='2026-11-29T14:05:00+08:00'
    assert case['replay_scope']['source_message_id'] is None
    assert case['replay_scope']['decision_event_id']=='boundary'


def test_frozen_history_order_survives_equal_clock_ticks(env,monkeypatch):
    from datetime import datetime,timezone
    from sqlalchemy import select
    import beta.evaluation_fixtures as module
    original=module.put
    def same_tick(*args,**kwargs):
        row=original(*args,**kwargs)
        row.created_at=datetime(2026,11,29,tzinfo=timezone.utc)
        return row
    monkeypatch.setattr(module,'put',same_tick)
    case=annotated_case(scheduled_annotation())
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id})
        install_fixture(db,session,case['fixture']);db.flush()
        history=list(db.scalars(select(Record).where(Record.owner==session.id,Record.kind=='message').order_by(Record.created_at,Record.id)))
        assert [r.payload['content'] for r in history]==[m['content'] for m in case['fixture']['history']]
        assert len({r.created_at for r in history})==len(history)


@pytest.mark.parametrize('fault',['missing','other_job','customer_arrived','naive_time'])
def test_invalid_scheduler_boundary_cannot_be_invented(fault):
    data=scheduled_annotation();events=data['snapshot']['events']
    trigger=next(e for e in events if e['id']=='boundary')
    if fault=='missing':events.remove(trigger)
    elif fault=='other_job':trigger['data']['job_id']='other'
    elif fault=='naive_time':trigger['data']['business_time']='2026-11-29T14:05:00'
    else:events.insert(8,message('new-input','user','Wait'))
    with pytest.raises(ValueError):annotated_case(data)


def test_candidate_evaluation_replays_timer_without_new_customer_message(env,monkeypatch):
    import asyncio,json
    from sqlalchemy import select
    from beta.db import Job
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.evaluation import evaluate
    from beta.business_clock import business_now
    monkeypatch.setattr('beta.evaluation.load_suite',lambda:[])
    calls=[]
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,
                    'evidence':['replayed scheduled event'],'explanation':'fixture'})}
                return
            assert business_now().isoformat()=='2026-11-29T14:05:00+08:00'
            assert messages[-2]['content']=='[Assistant reply] [Prior wording only · claims unverified] Three people noted.'
            assert json.loads(messages[-1]['content'])['origin']=='system_scheduler'
            assert 'Wrong answer' not in str(messages) and 'Now four' not in str(messages)
            calls.append(messages)
            yield {'type':'tool','id':'wait','name':'wait','arguments':'{"reason":"No new value"}'}
    with env[1]() as db:
        cfg=default_configuration('test');cfg['provider']='test'
        cfg['policy']['quiet_start']=cfg['policy']['quiet_end']=0
        release=put(db,'release',compile_catalog_release(cfg,{},trial=True))
        a=put(db,'annotation',scheduled_annotation())
        candidate=put(db,'candidate',{'proposal':{'validation_variants':[]}},owner=a.id)
        job=Job(kind='evaluation',status='running',dedup_key='timer-replay',owner=candidate.id,
            payload={'release_id':release.id,'candidate_id':candidate.id,'critical_repeats':1})
        db.add(job);db.commit();jid=job.id
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==1
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert result['failure'] is None
        output=result['dialogue'][0]
        assert 'input' not in output and output['terminal_action']=='wait'
        assert output['trip']['party_size']['value']==3
        assert output['tool_evidence'][0]['name']=='wait'


@pytest.mark.parametrize('corruption',['missing_target','future_evidence','assistant_evidence','wrong_quote','proactive'])
def test_replay_rejects_false_context(corruption):
    data=deepcopy(annotation());events=data['snapshot']['events']
    if corruption=='missing_target':data['message_id']='missing'
    elif corruption=='future_evidence':events[1]['data']['after']['evidence'][0]['source_id']='future'
    elif corruption=='assistant_evidence':events[1]['data']['after']['evidence'][0]['source_id']='a1'
    elif corruption=='wrong_quote':events[1]['data']['after']['evidence'][0]['quote']='Six people'
    else:events.insert(6,message('prior-answer','assistant','Already answered'))
    with pytest.raises(ValueError):annotated_case(data)


def test_candidate_evaluation_uses_original_assistant_context_once(env, monkeypatch):
    import asyncio
    import json
    from sqlalchemy import select
    from beta.db import Job
    from beta.catalog_release import compile_catalog_release, default_configuration
    from beta.evaluation import evaluate
    monkeypatch.setattr('beta.evaluation.load_suite', lambda: [])
    calls=[]
    class Model:
        def __init__(self, _): pass
        async def stream(self, system, messages, *args):
            if system.startswith('评估接待演练'):
                yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,
                    'evidence':['original context retained'],'explanation':'test fixture'})}
                return
            text=system+json.dumps(messages)
            assert 'Would you prefer a slower pace?' in text
            assert 'Actually three people' in text
            assert 'Wrong answer for two' not in text and 'Now four people' not in text
            assert 'current_platform' in text
            calls.append(text)
            yield {'type':'text','text':'Three people, understood.'}
    with env[1]() as db:
        config=default_configuration('test');config['provider']='test'
        release=put(db,'release',compile_catalog_release(config,{},trial=True))
        a=put(db,'annotation',annotation())
        candidate=put(db,'candidate',{'proposal':{'validation_variants':[]}},owner=a.id)
        job=Job(kind='evaluation',status='running',dedup_key='replay',owner=candidate.id,
            payload={'release_id':release.id,'candidate_id':candidate.id,'critical_repeats':1})
        db.add(job);db.commit();jid=job.id
    asyncio.run(evaluate(env[1],jid,Model))
    assert len(calls)==1
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid)).payload
        assert result['failure'] is None
        assert result['replay_scope']['target_message_id']=='target'
        assert result['replay_scope']['later_events_excluded']==2
        final=db.scalar(select(Record).where(Record.kind=='evaluation',Record.owner==release.id))
        assert final.payload['candidate_id']==candidate.id


def test_plan_replay_uses_pre_turn_version_and_fresh_isolated_identifiers(env):
    from sqlalchemy import select
    data=annotation()
    original={'id':'original-plan','trip_id':'original-trip','version':1,'source_event_revision':2,
              'items':[{'module_id':'a'},{'module_id':'b'}]}
    tool={'id':'create-plan','kind':'tool','data':{'name':'revise_plan',
        'result':{'status':'success','plan':original}}}
    data['snapshot']['events'].insert(3,tool)
    later=deepcopy(tool);later['id']='later-edit';later['data']['result']['plan']['version']=2
    later['data']['result']['plan']['items']=[{'module_id':'c'}]
    data['snapshot']['events'].insert(-2,later)
    case=annotated_case(data)
    assert case['replay_scope']['restored_plans']==1
    assert case['fixture']['replay_plans'][0]['version']==1
    with env[1]() as db:
        generated=[]
        for _ in range(2):
            trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
            session=put(db,'session',{'trip_id':trip.id})
            install_fixture(db,session,case['fixture'])
            plan=db.scalar(select(Record).where(Record.kind=='travel_plan',Record.owner==session.id))
            assert plan.payload['trip_id']==trip.id
            assert [i['module_id'] for i in plan.payload['items']]==['a','b']
            assert plan.payload['source_event_revision']==session.revision
            assert plan.payload['version']==1 and plan.id!='original-plan'
            generated.append(plan.id)
        assert generated[0]!=generated[1]
        assert db.get(Record,'original-plan') is None


def constrained_annotation():
    data=annotation()
    plan={'id':'original-plan','trip_id':'original-trip','source_event_revision':2,
          'items':[{'module_id':'a'}], 'constraints':{
              'party_size':{'value':2,'state':'known','evidence':[
                  {'source_id':'u1','source_kind':'customer_event','quote':'Two people'}]},
              'duration':{'state':'unknown'}}}
    data['snapshot']['events'].insert(3,{'id':'plan','kind':'tool','data':{
        'name':'revise_plan','result':{'status':'success','plan':plan}}})
    return data


def test_plan_conditions_replay_preserves_state_and_rebinds_sources(env):
    from sqlalchemy import select
    data=constrained_annotation();before=deepcopy(data)
    case=annotated_case(data)
    assert case['fixture']['plan_constraint_sources']['original-plan']['party_size']==[
        {'history_index':0,'quote':'Two people'}]
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id})
        install_fixture(db,session,case['fixture'])
        plan=db.scalar(select(Record).where(Record.kind=='travel_plan',Record.owner==session.id))
        claim=plan.payload['constraints']['party_size']
        source=db.get(Record,claim['evidence'][0]['source_id'])
        assert claim['value']==2 and source.id!='u1' and source.owner==session.id
        assert source.payload['content']=='Two people, stay on this platform'
        assert plan.payload['constraints']['duration']['state']=='unknown'
        assert claim['updated_event_revision']==session.revision
    assert data==before


@pytest.mark.parametrize('corruption',['assistant','later','wrong_quote','after_plan'])
def test_plan_conditions_cannot_replay_invented_or_future_evidence(corruption):
    data=constrained_annotation();events=data['snapshot']['events']
    ref=events[3]['data']['result']['plan']['constraints']['party_size']['evidence'][0]
    if corruption=='assistant':ref.update(source_id='a1',quote='slower pace')
    elif corruption=='later':ref.update(source_id='future',quote='four people')
    elif corruption=='wrong_quote':ref['quote']='Five people'
    else:
        events.insert(4,message('between','user','Two people'))
        ref['source_id']='between'
    with pytest.raises(ValueError,match='customer evidence'):annotated_case(data)


def test_fixture_requires_complete_plan_source_mapping(env):
    fixture=annotated_case(constrained_annotation())['fixture']
    del fixture['plan_constraint_sources']
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id})
        with pytest.raises(ValueError,match='source mapping'):install_fixture(db,session,fixture)


@pytest.mark.parametrize('reference',[
    {'history_index':99,'quote':'Two people'},
    {'history_index':1,'quote':'slower pace'},
    {'history_index':0,'quote':'Five people'},
])
def test_fixture_does_not_trust_a_corrupted_plan_source_mapping(env,reference):
    fixture=annotated_case(constrained_annotation())['fixture']
    fixture['plan_constraint_sources']['original-plan']['party_size']=[reference]
    with env[1]() as db:
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        session=put(db,'session',{'trip_id':trip.id})
        with pytest.raises(ValueError,match='Plan evidence'):install_fixture(db,session,fixture)
