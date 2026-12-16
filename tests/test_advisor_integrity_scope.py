"""Ensure that dialogue state, regional evidence and price cards stay separate."""
import asyncio
from copy import deepcopy
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from beta.advisor_context import (days_from_consultation, prepare_advisor_context,
                                  public_service_limits, service_evidence)
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from test_advisor_context import snapshot
from test_reference_prices import graph


@pytest.mark.parametrize('trigger', ['guest_message', 'scheduled_review'])
def test_prior_lookup_is_a_pointer_not_current_terms(trigger):
    snap = snapshot()
    old = [
        dict(tool='search_catalog',source_call_id='a',arguments={},
             result={'matches':[{'entity':dict(kind='knowledge', id='old', names={'en':'Old article'},
                                              summary='old region policy'), 'destination_ids':['elsewhere']}]}),
        dict(tool='read_catalog', source_call_id='b', arguments={'ids':['old']},
             result={'items':[{'value':'hotel provision in other service mode'}]}),
        dict(tool='compare_options', source_call_id='c', arguments={'ids':['x','y']},
             result={'rows':[{'value':'former comparison only'}]}),
        dict(tool='quote', source_call_id='d', arguments={'product_id':'route','party_size':6},
             result={'total':'123456'}),
        dict(tool='load_skill', source_call_id='e', arguments={'name':'pricing'},
             result={'status':'success'}),
        dict(tool='read_catalog', source_call_id='f', requested_now=True, arguments={'ids':['route']},
             result={'items':[{'value':'current article'}]})]
    data = {'trip':{'destination':dict(state='known', value='local')},
            'conversation_focus':{'progress':{'trigger':trigger}},
            'retrieved_evidence':{'release_digest':snap['digest'],'sources':old}}
    before = deepcopy(data)
    new = prepare_advisor_context(snap,'sales',data)['retrieved_evidence']['sources']
    assert data==before
    assert new[0]['result']['previous_candidates']==[dict(id='old',kind='knowledge',destination_ids=['elsewhere'])]
    assert new[1]['arguments']=={'ids':['old']}
    assert all('result' not in entry for entry in new[1:4])
    assert new[3]['arguments']=={'product_id':'route'}
    assert new[4:]==old[4:]


@pytest.mark.parametrize('constraint', [None, 'qualifying_facts','qualifying_fact_ids','valid_until'])
def test_service_terms_are_all_visible_or_reloaded_together(constraint):
    limits = {'own_hotel':'Record it, then check coverage and rates.',
              'transfer':'An address does not confirm pickup eligibility.'}
    fact = dict(id='term',key='service_scope',value=limits)
    if constraint:
        fact[constraint]='additional condition'
    item, = public_service_limits([dict(id='r',kind='route',facts=[fact])])
    if constraint:
        assert 'conditions' not in item and item['see_full_conditions']
    else:
        assert item['conditions']==[limits]
    assert item['fact_ids']==['term'] and item['product_id']=='r'


def test_minimum_party_and_revised_return_have_no_assigned_room_or_endpoint():
    def customer(ref, words):
        return dict(source_kind='customer_event',source_id=ref,quote=words)
    bound = dict(min=3,max=None)
    trip = dict(party_size=dict(state='known', value=bound, evidence=[customer('g2','至少三位')]),
                dates={'old_departure':dict(state='known',value=dict(meaning='return',relation='not_after',
                      place='甲地',alternatives=[dict(year=2027,month=1,day=14)]),
                      evidence=[customer('g1','從甲地出發'),customer('g3','最晚14/1回吧')])})
    data = {'trip':trip, 'conversation_focus':{'progress':{'trigger':'guest_message'}}}
    before = deepcopy(data)
    with frozen_business_time('2026-12-02T04:00:00Z'):
        result = prepare_advisor_context(snapshot(),'sales',data)
        event, = days_from_consultation(trip['dates'])['by_event']
    assert data==before
    assert event['place'] is None and event['event_id']=='g3'
    assert (event['date'], event['meaning'],event['relation'])==('2027-01-14','return','not_after')
    assert result['timing_scope']['events']['old_departure']['value']['place']==''
    assert result['trip']['dates']['old_departure']['place_evidence']['recorded_interpretation']=='甲地'
    taken = service_evidence('quote',{}, {'status':'success'},trip,{})['party_scope']
    assert taken['final_count'] is None and taken['bounds']==bound
    assert taken['unknown']==['adults','children','relationship']
    trip['dates']['old_departure']['evidence'][-1]['quote']='最晚14/1回甲地'
    event, = days_from_consultation(trip['dates'])['by_event']
    assert event['place']=='甲地'


@pytest.mark.parametrize('mixed',[True, False])
def test_bound_quote_can_answer_mixed_question_without_closing_early(tmp_path,mixed):
    engine = create_engine('sqlite:///'+str(tmp_path/'consultation.db'))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine,expire_on_commit=False)
    cfg = default_configuration('catalog')
    release = compile_catalog_release(cfg,graph(),trial=True)
    with sessions.begin() as db:
        put(db,'release',release,id='v')
        put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='t')
        session = put(db,'session',{'release_id':'v','mode':'sales','trip_id':'t'},id='s')
        text = 'Price example for 3 adults?' + (' Can I ask about bringing my dog?' if mixed else '')
        put(db,'message',{'role':'user','content':text},owner='s')
        db.add(Job(id='j',kind='reply',owner='s',status='running',payload={'revision':session.revision},dedup_key='j'))

    class Probe:
        def __init__(self,_):
            self.round=0

        async def stream(self,system,messages,*args,**kwargs):
            self.round+=1
            if self.round==1:
                query=dict(product_id='r',party_size=3,children=0,group_type='shared',query_scope='reference')
                yield dict(type='tool',name='quote',id='cost',arguments=json.dumps(query))
                return
            if self.round==2:
                data=json.loads(messages[-1]['content'])
                direct=data['presentation_arguments']
                intermediate=data['current_consultation']['mixed_question_option']['price_card']
                assert direct['kind']=='reply' and intermediate=={**direct,'kind':'quote'}
                assert direct['quote_source_id']==data['quote_record_id']
                choice=intermediate if mixed else direct
                yield dict(type='tool',name='present',id='price',arguments=json.dumps({**choice,'display_language':'en'}))
                return
            assert mixed and self.round==3
            answer=dict(kind='consultation',customer_message='I would need to check whether pets can join this tour.')
            yield dict(type='tool',name='present',id='remaining',arguments=json.dumps(answer))

    with frozen_business_time('2026-12-06T12:00:00+08:00'):
        asyncio.run(reception(sessions,'j',Probe))
    with sessions() as db:
        assert db.get(Job,'j').status=='completed'
        rows=list(db.scalars(select(Record).where(Record.owner=='s')))
        card, = [r.payload for r in rows if r.kind=='presentation']
        assert card['quotation']['references'][0]['reference_total']=='22740'
        assert card['delivery_confirmed'] is False
        reply, = [r.payload for r in rows if r.kind=='message' and r.payload['role']=='assistant']
        assert ('pets' in reply['content']) is mixed
        assert 'PRIVATE' not in str(card) and 'PRIVATE' not in str(reply)
    engine.dispose()
