from copy import deepcopy
import json

from beta.business_clock import business_now
from beta.context import source_context, catalogue_fact_context
from beta.db import put
from beta.evidence_projection import compact_evidence
from test_boundaries import env


def fact_result():
    return {'status': 'success', 'source_as_of': business_now().date().isoformat(), 'items': [{
        'id': 'route', 'kind': 'route', 'names': {'en': 'Test route'},
        'facts': [
            {'id': 'included', 'key': 'included', 'value': '4 nights, four-diamond label', 'evidence': [{'source_id': 'business'}]},
            {'id': 'rating', 'key': 'rating', 'value': {'authority': {'state': 'unknown'}, 'equivalent_star_rating': {'state': 'unknown'}}, 'evidence': [{'source_id': 'business'}]},
            {'id': 'exception', 'key': 'included', 'value': 'Breakfast excluded on departure day', 'scope': {'product_ids': ['route']}, 'evidence': [{'source_id': 'exception'}]},
        ],
        'availability': {'state': 'unknown'}, 'operating_conditions': [{'value': 'Dates unconfirmed'}],
        'material_references': [{'id': 'image', 'caption': 'Full image description ' * 1500}],
        'itinerary': {'days': [{'day': 1, 'description': 'Detailed day ' * 1500}]},
        'financial_terms': [{'unit': 'unknown', 'value': 20}],
    }]}


def test_large_display_cannot_evict_complete_source_facts(env):
    with env[1]() as db:
        result = fact_result()
        source = put(db, 'tool', {'name': 'read_catalog', 'arguments': {'ids': ['route'], 'detail_level': 'complete'},
            'result': result, 'release_digest': 'fixed'}, owner='s')
        before = deepcopy(source.payload)
        display = put(db, 'tool', {'name': 'present', 'arguments': {'ids': ['route'], 'kind': 'introduction'},
            'result': {'status': 'success', 'source_as_of': business_now().date().isoformat(), 'kind': 'introduction',
                       'items': [{'value': 'Long displayed reference ' * 800}]}, 'release_digest': 'fixed'}, owner='s')
        view = source_context(db, 's', {'digest': 'fixed'}, max_chars=6000)
        kept = next(e for e in view['sources'] if e['source_call_id'] == source.id)
        assert kept['result']['items'][0]['facts'] == result['items'][0]['facts']
        assert kept['result']['items'][0]['availability'] == {'state': 'unknown'}
        assert kept['result']['items'][0]['operating_conditions'] == result['items'][0]['operating_conditions']
        assert kept['context_view']['kind'] == 'catalogue_facts'
        assert len(json.dumps(compact_evidence(view['sources']), ensure_ascii=False)) <= 6000
        assert any(e['source_call_id'] == display.id for e in view['omitted_reload_if_needed'])
        assert source.payload == before


def test_projection_omits_collections_explicitly_never_slices_conflicting_facts():
    result = fact_result()
    entry = {'tool': 'read_catalog', 'arguments': {'ids': ['route']}, 'result': result, 'source_call_id': 'call'}
    view = catalogue_fact_context(entry)
    item = view['result']['items'][0]
    assert item['facts'] == result['items'][0]['facts']
    assert 'material_references' not in item and 'itinerary' not in item and 'financial_terms' not in item
    reloads = [o['reload'] for o in view['context_view']['omitted']]
    assert {r['arguments']['dimensions'][0] for r in reloads} == {'materials', 'itinerary', 'financial_terms'}
    assert all(r['arguments']['ids'] == ['route'] for r in reloads)
    assert 'material_references' in result['items'][0]


def test_oversized_fact_group_remains_explicitly_unavailable(env):
    with env[1]() as db:
        result = fact_result()
        result['items'][0]['facts'][0]['value'] = 'Unabridged product conditions ' * 2000
        row = put(db, 'tool', {'name': 'read_catalog', 'arguments': {'ids': ['route']},
            'result': result, 'release_digest': 'fixed'}, owner='s')
        view = source_context(db, 's', {'digest': 'fixed'}, max_chars=1000)
        assert not view['sources']
        assert view['omitted_reload_if_needed'][0]['source_call_id'] == row.id


def test_large_read_retains_every_structured_day_with_overnight_and_unknowns(env):
    result = fact_result()
    days = [{
        'day': day, 'module_id': f'm{day}', 'state': 'partial',
        'activities': [{'value': f'Activity {day}', 'evidence': [{'source_id': 'poster', 'pointer': f'DAY {day}'}]}],
        'overnight': {'value': f'Hotel {day}; reference only, inventory unknown',
                      'state': 'known', 'evidence': [{'source_id': 'poster', 'pointer': f'DAY {day}'}]},
        'transport': {'state': 'unknown'},
        'coverage': {'activities': 'documented', 'transport': 'unknown'},
        'source_text': ['Original paragraph ' * 1000],
    } for day in range(1, 12)]
    result['items'][0]['itinerary'] = {'state': 'partial', 'days': days}
    before = deepcopy(result)
    with env[1]() as db:
        row = put(db, 'tool', {'name': 'read_catalog', 'arguments': {'ids': ['route']},
            'release_digest': 'fixed', 'result': result}, owner='s')
        context = source_context(db, 's', {'digest': 'fixed'})
        kept = next(e for e in context['sources'] if e['source_call_id'] == row.id)
        outline = kept['result']['items'][0]['itinerary_outline']
        assert outline['state'] == 'partial'
        assert outline['days'] == [{k: v for k, v in d.items() if k != 'source_text'} for d in days]
        assert len(json.dumps(compact_evidence(context['sources']), ensure_ascii=False)) <= 16000
        assert any(o['reload']['arguments']['dimensions'] == ['itinerary'] for o in kept['context_view']['omitted'])
        assert row.payload['result'] == before
        # Capacity never keeps only early days, or strips evidence/unknowns.
        small = source_context(db, 's', {'digest': 'fixed'}, max_chars=3500)
        assert 'itinerary_outline' not in small['sources'][0]['result']['items'][0]
        assert small['sources'][0]['result']['items'][0]['facts'] == before['items'][0]['facts']


def test_outline_is_not_added_to_a_read_without_an_itinerary():
    result = fact_result()
    del result['items'][0]['itinerary']
    entry = {'tool': 'read_catalog', 'arguments': {'ids': ['route']}, 'result': result, 'source_call_id': 'call'}
    assert 'itinerary_outline' not in catalogue_fact_context(entry, retain_itinerary=True)['result']['items'][0]
