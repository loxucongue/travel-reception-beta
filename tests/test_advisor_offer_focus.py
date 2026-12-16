"""Offline checks of previously displayed quotes during cross-route queries."""
from copy import deepcopy
import json

import pytest

from beta.advisor_context import prepare_advisor_context
from beta.business_clock import frozen_business_time
from scripts.advisor_focus_trial import OUT, NEXT, allowance, CAP, prior, read
from test_advisor_compared_offer import comparison
from test_advisor_continuity_projection import snapshot


def test_continuation_honors_spent_amount_and_holdout():
    a = dict(id=prior.TASK, task_cap_cny=12, spent_at_start=100)
    original = dict(approved=True, reserved_cny=107.44, limit_cny=157, authorizations=[a])
    ledger = deepcopy(original)
    allowance(ledger, a, 7.44)
    assert ledger == original and CAP == 4.56
    for changes, charge in ((dict(limit_cny=156.99), 7.44), (dict(approved=False), 7.44),
                            (dict(reserved_cny=107.45), 7.45), ({}, 7.43)):
        with pytest.raises(ValueError):
            allowance({**ledger, **changes}, a, charge)


@pytest.mark.parametrize('tool, args', [
    ('quote', {}), ('quote', {'query_scope': 'current_trip'}),
    ('read_catalog', {}), ('compare_options', {}),
])
def test_lookup_scope_is_independent_of_party_arithmetic(tool, args):
    ctx = comparison()
    ctx['current_turn_actions'] = [dict(tool=tool, arguments=args)]
    ctx['method_entity_ids'] = ['one', 'other']
    data = prepare_advisor_context(snapshot(), 'sales', ctx)
    view = data['conversation_focus']['previous_route_discussion']
    assert view['displayed_quote_product']['id'] == 'one'
    assert [item['id'] for item in view['separately_inspected']] == ['other']
    assert not data['trip']


def test_comparison_preserves_displayed_quote_with_several_alternatives():
    ctx = comparison()
    release = snapshot()
    from beta.catalog_release import compile_catalog_release
    catalog = deepcopy(release['catalog'])
    for name in ['third', 'fourth']:
        entry = deepcopy(catalog['entities'][1])
        entry.update(id=name, names={'en': name}, facts=[])
        catalog['entities'].append(entry)
    snap = compile_catalog_release(release['config'], catalog, trial=True)
    ctx['method_entity_ids'] = ['other', 'third', 'fourth']
    data = prepare_advisor_context(snap, 'sales', ctx)
    view = data['current_product_evidence']
    assert {p['id'] for p in view['products']} == {'one', 'other', 'third'}
    omitted, = view['omitted']
    assert omitted['reload']['arguments']['ids'] == ['fourth']
    assert data['conversation_focus']['previous_route_discussion']['displayed_quote_product']['id'] == 'one'


@pytest.mark.parametrize('change', [
    dict(current_turn_actions=[dict(tool='update_trip', arguments={})]),
    dict(recent_quote_displays=[]), dict(active_release_id='old'),
    dict(trip={'selected_route': {'state': 'known', 'value': 'other'}}),
])
def test_no_comparison_without_qualified_prior_display(change):
    ctx = {**comparison(), 'current_turn_actions':[dict(tool='read_catalog', arguments={})], **change}
    view = prepare_advisor_context(snapshot(), 'sales', ctx)['conversation_focus']
    assert 'displayed_quote_product' not in view.get('previous_route_discussion', {})


SAVED = OUT / 'requests/1979-4-original/005.json'


@pytest.mark.skipif(not SAVED.exists(), reason='Local anonymised development case only')
def test_two_real_reads_without_explicit_query_scope():
    text = read(SAVED)['body']['messages'][0]['content']
    ctx = json.loads(text.split('\nRuntime context (data,')[1].splitlines()[1])['data']
    prior_discussion = json.loads(text.split('\nCurrent conversation focus (original speech, not policy):\n')[1]
                                  .splitlines()[0])['previous_route_discussion']
    assert not any('query_scope' in a['arguments'] for a in ctx['current_turn_actions'])
    assert ctx.pop('current_product_evidence')['omitted'][0]['id'] == 'au-cn-b8'
    ctx['last_text_discussion'] = dict(ids=prior_discussion['ids'], message_id=prior_discussion['message_id'],
                                      release_id=ctx['active_release_id'])
    ctx['conversation_focus'] = {'progress': {'trigger': 'guest_message'}}
    with frozen_business_time(ctx['business_time']):
        data = prepare_advisor_context(read(NEXT/'candidate.json'), 'sales', ctx)
    scope = data['conversation_focus']['previous_route_discussion']
    assert scope['displayed_quote_product']['id'] == 'au-cn-l8'
    assert [p['id'] for p in scope['separately_inspected']] == ['au-cn-b8']
    assert not data['current_product_evidence']['omitted']


def test_amount_and_origin_project_guest_evidence_without_making_choices():
    from beta.advisor_context import guest_focus
    config = snapshot()['config']
    def claim(words, state):
        return dict(state=state, evidence=[dict(source_id='guest', source_kind='customer_event', quote=words)])
    data = {'trip': {'budget': claim('The trip budget is 8000, flights are extra', 'known'),
                     'origin': claim('那台灣出發呢？', 'inferred')}}
    data['conversation_focus'] = dict(
        customer_statements_newest_first=[dict(event_id='guest', content='那台灣出發呢？')],
        progress=dict(trigger='guest_message', inbound_event='guest'))
    before = deepcopy(data)
    focus = guest_focus(data, config, 'sales')
    sources = focus['guest_sources']
    rows = {r['field']: r for r in sources}
    assert rows['origin']['state'] == 'inferred' and 'return destination' in rows['origin']['scope']
    assert rows['origin']['guest_evidence']['words'] == '那台灣出發呢？'
    assert 'flights' in rows['budget']['scope'] and 'value' not in rows['budget']
    assert data == before
    assert 'comparison question' in focus['exchange']['scope']
    data['trip']['origin']['evidence'][0]['source_kind'] = 'assistant'
    assert [r['field'] for r in guest_focus(data, config, 'sales')['guest_sources']] == ['budget']



def display_only():
    ctx = comparison()
    del ctx['last_text_discussion']
    ctx['last_single_product_display'] = dict(kind='quote', product_id='one', release_id='v2')
    ctx['method_entity_ids'] = ['other', 'one']
    ctx['current_turn_actions'] = [dict(tool='read_catalog', arguments={})]
    return ctx


def test_display_alone_is_never_a_text_statement_or_a_selection():
    ctx = display_only()
    data = prepare_advisor_context(snapshot(), 'sales', ctx)
    view = data['conversation_focus']['previous_route_discussion']
    assert view['source'] == 'quote_display' and 'message_id' not in view
    assert view['displayed_quote_product']['id'] == 'one'
    assert [p['id'] for p in view['separately_inspected']] == ['other']
    assert not data['trip']


@pytest.mark.parametrize('change', [
    dict(last_single_product_display={'kind':'quote','product_id':'one','release_id':'old'}),
    dict(last_single_product_display={'kind':'intro','product_id':'one','release_id':'v2'}),
    dict(last_single_product_display={}), dict(recent_quote_displays=[]),
    dict(last_text_discussion={'ids':['other','one'],'release_id':'v2','message_id':'msg'}),
    dict(method_entity_ids=['other']), dict(trip={'selected_route':{'value':'other','state':'known'}}),
])
def test_prior_display_does_not_supply_missing_or_conflicting_discussion(change):
    data = prepare_advisor_context(snapshot(), 'sales', {**display_only(), **change})
    assert 'displayed_quote_product' not in data['conversation_focus'].get('previous_route_discussion', {})


CONTINUOUS = NEXT / 'D/requests/1979-B-1/019.json'


@pytest.mark.skipif(not CONTINUOUS.exists(), reason='Local anonymised development case only')
def test_three_real_products_after_card_quote_without_text_reference():
    request = read(CONTINUOUS)
    assert request['turn'] == 4
    text = request['body']['messages'][0]['content']
    ctx = json.loads(text.split('\nRuntime context (data,')[1].splitlines()[1])['data']
    assert ctx.pop('current_product_evidence')['omitted'][0]['id'] == 'au-cn-b8'
    assert ctx['last_single_product_display']['kind'] == 'quote'
    ctx['conversation_focus'] = {'progress': {'trigger': 'guest_message'}}
    with frozen_business_time(ctx['business_time']):
        data = prepare_advisor_context(read(NEXT/'candidate.json'), 'sales', ctx)
    scope = data['conversation_focus']['previous_route_discussion']
    assert scope['displayed_quote_product']['id'] == 'au-cn-l8'
    assert {x['id'] for x in scope['separately_inspected']} == {'au-cn-p9', 'au-cn-b8'}
    view = data['current_product_evidence']
    assert not view['omitted']
    from beta.advisor_context import _view_size
    assert sum(map(_view_size, view['products'])) <= 18000
    primary = view['products'][0]
    assert primary['id'] == 'au-cn-l8' and len(primary['facts']) == 8
    assert primary['overnight_sequence'] and 'available_dimensions' in primary['not_loaded']
