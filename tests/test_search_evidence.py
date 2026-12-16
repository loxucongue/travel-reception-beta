"""Source / wire separation. No network access or specific customer phrase is required."""
import asyncio
from copy import deepcopy
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.context import source_context
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from beta.search_evidence import discovery_view
from test_reference_prices import graph


def allowance(days, state='known', scope='local_itinerary', source='customer_event'):
    return dict(duration=dict(state=state,value=dict(days=days,scope=scope),
        evidence=[dict(source_kind=source,source_id='g',quote='Five days in the region')]))


def response(score=3):
    return dict(status='success', matches=[
        dict(lexical_score=score, entity=dict(id='r',kind='route',names={'en':'Option'},summary='Conditions')),
        dict(lexical_score=score, entity=dict(id='k',kind='knowledge',names={'en':'Other'}))])


@pytest.mark.parametrize('trip,scoped', [
    (allowance(5),True), (allowance(8),False), (allowance(5,state='inferred'),False),
    (allowance({'min':6,'max':9}),False),(allowance({'min':9}),True),
    (allowance({'max':7}),True),(allowance(5,source='business_document'),False),
    (allowance(5,scope='whole_trip'),False),({},False)])
def test_alternative_is_reopenable_and_never_overwrites_prior_guest_days(trip, scoped):
    snap=compile_catalog_release(default_configuration('catalog'),graph(),trial=True)
    result=response()
    before=deepcopy((trip,result))
    seen=discovery_view(result,dict(query='look',constraints=dict(duration_days=8)),trip,snap,'sales')
    assert (trip,result)==before
    assert ('duration_comparison' in seen) is scoped
    if not scoped:
        assert seen==result
        return
    comparison=seen['duration_comparison']
    assert comparison['agent_explored_days']==8 and comparison['travel_feasibility'] is None
    assert comparison['guest_stated_local_days']==trip['duration']['value']['days']
    assert [m['id'] for m in seen['route_index']['entries']]==['r']
    assert seen['matches']==result['matches'][1:]


def test_zero_score_is_not_an_answer_and_does_not_create_read_authority():
    result=response(0)
    view=discovery_view(result,dict(query='license'),{},dict(config=dict(tools=[])),'sales')
    assert view['topic_evidence']['answers_verified'] is None
    assert view['matches']==result['matches'] and 'route_index' not in view
    assert discovery_view(result,dict(query=''),{},None,'sales')==result


def test_provider_sees_a_directory_and_storage_keeps_complete_search(tmp_path):
    engine=create_engine('sqlite:///'+str(tmp_path/'session.db'))
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    cfg=default_configuration('catalog')
    catalog=graph().model_dump(mode='json')
    route=catalog['entities'][0]
    route['duration_days']=dict(value=8,state='known',evidence=route['evidence'])
    release=compile_catalog_release(cfg,catalog,trial=True)
    with sessions.begin() as db:
        put(db,'release',release,id='v')
        put(db,'trip',{**TripNeeds(customer_id='c').model_dump(mode='json'),**allowance(5)},id='t')
        session=put(db,'session',dict(release_id='v',mode='sales',trip_id='t'),id='s')
        put(db,'message',dict(role='user',content='Five days in the region'),owner='s',id='g')
        put(db,'message',dict(role='user',content='Does this refer to a date?'),owner='s')
        db.add(Job(id='j',kind='reply',owner='s',status='running',payload={'revision':session.revision},dedup_key='test'))

    class Probe:
        def __init__(self,_):
            self.round=0
        async def stream(self,system,messages,*args,**kwargs):
            self.round+=1
            if self.round==1:
                yield dict(type='tool',name='search_catalog',id='s1',
                           arguments=json.dumps(dict(query='线路',constraints={'duration_days':8})))
                return
            if self.round==2:
                assert 'duration_comparison' in messages[-1]['content'] and 'route_index' in messages[-1]['content']
                yield dict(type='tool',name='read_catalog',id='r1',arguments=json.dumps(dict(ids=['r'])))
                return
            assert 'duration_days' in messages[-1]['content']
            yield dict(type='text',text='Simulated response')

    with frozen_business_time('2026-12-06T12:00:00+08:00'):
        asyncio.run(reception(sessions,'j',Probe))
    with frozen_business_time('2026-12-06T12:00:00+08:00'), sessions() as db:
        assert db.get(Job,'j').status=='completed'
        tools=list(db.scalars(select(Record).where(Record.owner=='s',Record.kind=='tool')))
        raw=next(r.payload['result'] for r in tools if r.payload['name']=='search_catalog')
        assert raw['matches'][0]['entity']['id']=='r' and 'route_index' not in raw
        sources=source_context(db,'s',release,mode='sales')['sources']
        search=next(e['result'] for e in sources if e['tool']=='search_catalog')
        assert search['route_index']['entries'][0]['id']=='r'
        assert db.get(Record,'t').payload['duration']['value']['days']==5
    engine.dispose()
