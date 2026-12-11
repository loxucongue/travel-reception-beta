from copy import deepcopy
import json

from beta.context import consultation_state
from beta.domain import TripNeeds, Claim


def test_empty_storage_defaults_are_not_a_model_questionnaire():
    trip=TripNeeds(customer_id='private-customer').model_dump(mode='json')
    original=deepcopy(trip)
    context=consultation_state(trip, {'channel_preference':Claim().model_dump(mode='json')})
    assert context['trip']=={} and context['communication']=={}
    assert len(json.dumps(context)) < len(json.dumps(trip))/3
    assert trip==original


def test_explicit_unknowns_corrections_false_values_and_routes_survive():
    source={'source_id':'customer-message','source_kind':'customer_event','quote':'Not decided yet'}
    trip=TripNeeds(customer_id='c').model_dump(mode='json')
    for key,state,value in [('dates','undecided',None),('budget','declined',None),('accessibility','inferred',False)]:
        trip[key]=Claim(value=value,state=state,evidence=[source],updated_event_revision=4,supersedes='old').model_dump(mode='json')
    trip['dates']={'departure':trip['dates']}
    trip['recommended_routes']=['route-a']
    trip['pending_questions']=[{'question':'Which hotel?','source_id':'m'}]
    communication={'proactive_permission':Claim(value=False,state='known',evidence=[source]).model_dump(mode='json')}
    expected=deepcopy(trip)
    result=consultation_state(trip,communication)
    for key in ('dates','budget','accessibility','recommended_routes','pending_questions'):
        assert result['trip'][key]==trip[key]
    assert result['communication']==communication
    assert 'selected_route' not in result['trip']
    result['trip']['dates']['departure']['evidence'][0]['quote']='changed projection'
    assert trip==expected
