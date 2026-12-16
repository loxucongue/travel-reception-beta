"""A reference lookup is not a receipt or a change of itinerary."""
from copy import deepcopy
import json

import pytest

from beta.advisor_context import prepare_advisor_context
from beta.business_clock import frozen_business_time
from scripts.advisor_coaching_trial import FOLDER, read
from test_advisor_continuity_projection import snapshot


def comparison():
    return dict(active_release_id='v2', trip={}, method_entity_ids=['other'],
                conversation_focus={'progress': {'trigger': 'guest_message'}},
                last_text_discussion={'release_id': 'v2', 'ids': ['one'], 'message_id': 'msg'},
                recent_quote_displays=[{'product_id': 'one', 'release_id': 'v2', 'presentation_id': 'q'}],
                current_turn_actions=[{'tool': 'quote', 'arguments': {'query_scope': 'reference'}}])


def test_project_confirmed_display_and_separate_checked_product():
    context = comparison()
    original = deepcopy(context)
    data = prepare_advisor_context(snapshot(), 'sales', context)
    prior = data['conversation_focus']['previous_route_discussion']
    assert prior['displayed_quote_product'] == {'id': 'one', 'names': {'en': 'one'}}
    assert prior['separately_inspected'] == [{'id': 'other', 'names': {'en': 'other'}}]
    first, second = data['current_product_evidence']['products']
    assert first['facts'][0]['value'] == 'two minimum'
    assert second['facts'][0]['value'] == 'four minimum'
    assert not data['trip'] and context == original


@pytest.mark.parametrize('alter', [
    lambda c: c.update(current_turn_actions=[]),
    lambda c: c.update(recent_quote_displays=[]),
    lambda c: c['recent_quote_displays'][0].update(release_id='old'),
    lambda c: c['last_text_discussion'].update(ids=['other', 'one']),
    lambda c: c['last_text_discussion'].update(release_id='old'),
    lambda c: c['trip'].update(selected_route={'state': 'known', 'value': 'other'}),
    lambda c: c.update(method_entity_ids=['one']),
    lambda c: c.update(method_entity_ids=['not-visible']),
])
def test_comparison_does_not_guess_the_prior_offer(alter):
    context = comparison()
    alter(context)
    data = prepare_advisor_context(snapshot(), 'sales', context)
    focus = data['conversation_focus']
    assert 'displayed_quote_product' not in focus.get('previous_route_discussion', {})
    assert 'separately_inspected' not in focus.get('previous_route_discussion', {})


ARCHIVE = FOLDER / 'pairs/D/requests/1979-B-1/018.json'


@pytest.mark.skipif(not ARCHIVE.is_file(), reason='Requires local redacted Flash trace')
def test_rebuild_evidence_for_historical_alternative_read():
    # Reconstruct only the verified inputs used by the product projection.
    # The original Flash answer remains unchanged in the review.
    trace = read(ARCHIVE)
    assert trace['turn'] == 4
    system = trace['body']['messages'][0]['content']
    context = json.loads(system.split('\nRuntime context (data,')[1].splitlines()[1])['data']
    focus = json.loads(system.split('\nCurrent conversation focus (original speech, not policy):\n')[1].splitlines()[0])
    discussion = focus['previous_route_discussion']
    context['last_text_discussion'] = dict(message_id=discussion['message_id'], ids=discussion['ids'],
                                           release_id=context['active_release_id'])
    context['conversation_focus'] = {'progress': {'trigger': 'guest_message'}}
    old = context.pop('current_product_evidence')
    assert [(p['id'], len(p['facts'])) for p in old['products']] == [('au-cn-b8', 7), ('au-cn-l8', 1)]
    with frozen_business_time(context['business_time']):
        data = prepare_advisor_context(read(FOLDER / 'pairs/candidate.json'), 'sales', context)
    quoted, other = data['current_product_evidence']['products']
    assert quoted['id'] == 'au-cn-l8' and len(quoted['facts']) == 8
    assert other['id'] == 'au-cn-b8' and other['reload']['arguments']['ids'] == ['au-cn-b8']
    assert 'facts' in other['not_loaded'] and not other['facts']
    boundaries = data['conversation_focus']['previous_route_discussion']
    assert boundaries['displayed_quote_product']['id'] == quoted['id']
    assert [r['id'] for r in boundaries['separately_inspected']] == [other['id']]
