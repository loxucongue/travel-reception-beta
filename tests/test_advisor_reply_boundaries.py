from copy import deepcopy

import pytest

from beta.advisor_context import guest_focus
from beta.presentation_context import model_tool_result


def test_handoff_keeps_the_guest_range_and_drops_it_after_an_exact_correction():
    config = {'modes': {'m': {'proactive_contact': True}}, 'policy': {}, 'tools': []}
    claim = {'state': 'known', 'value': {'min': 3, 'max': None},
             'evidence': [{'source_id': 'a', 'source_kind': 'customer_event', 'quote': 'at least three'}]}
    data = {'trip': {'party_size': claim}}
    row = guest_focus(data, config, 'm')['guest_sources'][0]
    assert row['settled_headcount'] is None
    assert row['whole_party_or_range'] == {'min': 3, 'max': None}
    claim.update(value=4, evidence=[{'source_id': 'b', 'source_kind': 'customer_event', 'quote': 'four'}])
    row = guest_focus(data, config, 'm')['guest_sources'][0]
    assert 'settled_headcount' not in row and row['whole_party_or_range'] == 4


@pytest.mark.parametrize('field,value', [('channel_preference', 'current_platform'),
                                          ('proactive_permission', 'declined'),
                                          ('contact_status', 'provided')])
def test_next_action_context_only_after_communication_write(field, value):
    args = {'field': field}
    outcome = {'status': 'success', 'claim': {'value': value}}
    original = deepcopy(outcome)
    assert model_tool_result('update_communication', args, outcome)['service_now']
    assert outcome == original
    rejected = dict(outcome, status='invalid_arguments')
    assert model_tool_result('update_communication', args, rejected) == rejected
    assert model_tool_result('update_communication', args, {'status':'success'}) == {'status':'success'}


def test_unpriced_party_bounds_are_not_a_room_charge_or_a_final_count():
    raw = {'status': 'insufficient_data', 'financial_terms': [], 'quote_kind': 'unpriced',
           'query_party_bounds': {'min': 3, 'max': 5}}
    view = model_tool_result('quote', {}, raw)
    assert view['party_scope'] == {'bounds': raw['query_party_bounds'], 'final_count': None,
                                  'meaning': view['party_scope']['meaning']}
    assert view['room_cost_status']['payable'] is None
    assert 'party_scope' not in raw
    exact = {'financial_terms': [], 'quote_kind': 'priced'}
    view = model_tool_result('quote', {}, exact)
    assert not {'party_scope','room_cost_status'}.intersection(view)


def test_review_never_converts_a_room_request_to_people_or_ages():
    from beta.advisor_context import service_evidence
    def known(value):
        return dict(state='known', value=value, evidence=[dict(source_kind='customer_event',
                    source_id='source', quote='four of us, three rooms')])
    trip={'party_size':known(4), 'composition':known({'room_request':'three rooms'})}
    config={'modes':{'m':{'proactive_contact':False}}, 'policy':{}, 'tools':[]}
    data={'trip':trip, 'conversation_focus':{'progress':{'trigger':'scheduled_review'}}}
    before=deepcopy(data)
    current=guest_focus(data,config,'m')['party_scope']
    assert current['unknown']==['adults','children','relationship'] and data==before
    result={'status':'insufficient_data','quote_kind':'unpriced'}
    assert service_evidence('quote',{},result,trip,{})['party_scope']==current
    trip['composition']=known({'adults':2,'children':1})
    trip['party_size']=known(3)
    assert 'fare_scope' in service_evidence('quote',{},result,trip,{})
    assert 'fare_scope' in service_evidence('quote',{'query_scope':'reference'},{'status':'success'},trip,{})
    trip['composition']['state']='inferred'
    assert 'fare_scope' not in service_evidence('quote',{},result,trip,{})
    trip['composition']=known({'adults':3,'children':0})
    assert 'children' not in guest_focus(data,config,'m')['party_scope']['unknown']


def test_timer_compares_last_shown_stage_with_the_same_task():
    from beta.advisor_context import progress
    from types import SimpleNamespace
    receipt=dict(task_id='p',stage='pending')
    history=[SimpleNamespace(id='1',payload=dict(role='assistant',action='work_status',work_receipt=receipt))]
    cfg={'modes':{'m':{'proactive_contact':False}}, 'policy':{}, 'tools':[]}
    task=dict(task_id='p',status='pending',source_id='s')
    def view():
        data={'conversation_focus':{'progress':progress(history,True)},'unfinished_help':[task]}
        return guest_focus(data,cfg,'m')['review_evidence']
    assert view()['unchanged_work']['has_new_status'] is False
    assert 'work_shown' not in progress(history,False)
    task['status']='checking'
    assert 'unchanged_work' not in view()
    task.update(task_id='other',status='pending')
    assert 'unchanged_work' not in view()
    task.update(task_id='p')
    history.append(SimpleNamespace(id='2',payload=dict(role='user',content='thanks')))
    assert 'unchanged_work' not in view()


def test_missing_room_term_offers_conditional_reply_only_when_allowed():
    from beta.presentation_context import add_charge_coverage
    for enabled in (True,False):
        data={'id':'route','financial_terms':[]}
        add_charge_coverage(data,enabled)
        option=data['charge_coverage'].get('unconfirmed_room_reply')
        assert option==({'kind':'reply','ids':['route'],'reply_fields':['room_supplement']} if enabled else None)
