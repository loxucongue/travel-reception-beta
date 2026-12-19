"""Route hand-off regressions. No external fixtures or provider calls."""
from copy import deepcopy
from types import SimpleNamespace

import pytest

import beta.route_basis as basis


@pytest.fixture
def projection(monkeypatch):
    def known(value):
        return {'state': 'known', 'value': value, 'evidence': [{'source_id': 'frozen'}]}

    def route(pid, start, end, days, label):
        return {'id': pid, 'kind': 'route', 'names': {'en': pid},
                'start_place': known(start), 'end_place': known(end), 'duration_days': known(days),
                'itinerary': {'days': [{'day': 2, 'activities': [known(label)]}]}}

    rows = [route('base', 'Port', 'City', 7, 'Gardens'),
            route('alternative', 'City', 'City', 7, 'Summit'),
            route('extra', 'Port', 'City', 8, 'River')]
    snapshot = {'config': {'tools': ['read_catalog']}, 'catalog': {'entities': rows}}
    calls = []

    def read(release, tool, arguments, *, mode):
        assert release is snapshot
        calls.append((mode, tool, arguments))
        return {'status': 'success', 'items': [e for e in rows if e['id'] in arguments['ids']]}

    monkeypatch.setattr(basis, 'read_call', read)
    context = {
        'active_release_id': 'current',
        'conversation_focus': {'progress': {'trigger': 'guest_message'}},
        '_route_opening': basis.opening_guest([SimpleNamespace(
            id='first', payload={'role': 'user', 'content': 'No mountains please.'})]),
        'history_window': {'first_visible_event_id': 'first', 'older_messages': 0},
        'recorded_introductions': [{'product_id': 'base', 'release_id': 'current', 'complete': True}],
        'recent_quote_displays': [{'product_id': 'alternative', 'has_price': True, 'release_id': 'current'}],
        'last_text_discussion': {'ids': ['alternative', 'extra'], 'release_id': 'current'},
        'method_entity_ids': ['non_route_fact'],
    }
    return snapshot, context, calls


def test_original_and_alternatives_survive_unrelated_lookups(projection):
    snapshot, context, calls = projection
    before = deepcopy(context)
    result = basis.route_basis(snapshot, 'foreign', context)
    assert context == before
    assert result['opening_guest_event'] == {'event_id': 'first', 'words': 'No mountains please.'}
    routes = result['by_route']
    assert routes['base']['local_start'] == 'Port'
    assert routes['alternative']['local_start'] == 'City'
    assert routes['alternative']['documented_activities_by_day']['2'] == ['Summit']
    assert 'previously_priced' in routes['alternative']['evidence_roles']
    assert routes['extra']['local_days'] == 8
    assert 'previously_priced' not in routes['extra']['evidence_roles']
    assert len(calls) == 1 and calls[0][:2] == ('foreign', 'read_catalog')


def test_unknown_never_borrowed_and_hidden_history_stays_hidden(projection):
    snapshot, context, _ = projection
    snapshot['catalog']['entities'][1]['start_place']['state'] = 'inferred'
    snapshot['catalog']['entities'][1]['duration_days']['evidence'] = []
    context['history_window']['older_messages'] = 1
    result = basis.route_basis(snapshot, 'foreign', context)
    assert 'opening_guest_event' not in result
    assert result['by_route']['alternative']['local_start'] is None
    assert result['by_route']['alternative']['local_days'] is None


def test_no_single_route_or_stale_review(projection):
    snapshot, context, calls = projection
    context['last_text_discussion']['ids'] = ['base']
    context['recent_quote_displays'][0]['release_id'] = 'stale'
    assert basis.route_basis(snapshot, 'foreign', context) is None
    context['conversation_focus']['progress']['trigger'] = 'scheduled_review'
    context['method_entity_ids'] = ['extra']
    assert basis.route_basis(snapshot, 'foreign', context) is None
    assert not calls


def test_deny_does_not_fall_back_to_raw_catalogue(projection, monkeypatch):
    snapshot, context, _ = projection
    monkeypatch.setattr(basis, 'read_call', lambda *a, **kw: {'status': 'not_applicable'})
    assert basis.route_basis(snapshot, 'foreign', context) is None
