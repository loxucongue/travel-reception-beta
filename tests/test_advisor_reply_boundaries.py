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
