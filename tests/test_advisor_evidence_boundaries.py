"""Decision support must preserve evidence and a guest's unconfirmed intent."""
from copy import deepcopy
import json

import pytest

from beta.advisor_context import service_evidence, _previous_candidates
from beta.catalog_actions import schemas
from beta.search_evidence import discovery_view, local_request
from beta.presentation_context import model_tool_result, displayed_fare_scope
from test_discovery_context import release
from test_search_evidence import allowance


def result():
    matches = []
    for i, key in enumerate(['a','b','c']):
        entry = dict(id=key,kind='route',names={'en':key},summary='pitch',
                     duration_days={'state':'known','value':i+4},themes=['hills'])
        matches.append(dict(entity=entry,lexical_score=8-i,preference_matches=1,
                            unknown_constraints=['start'],ambiguous_constraints=['season'],
                            planning_conditions={'inventory':'unchecked'*240},matched_query_words=['hill']))
    matches.insert(1,dict(entity={'id':'k','kind':'knowledge'},lexical_score=2))
    return dict(status='success',matches=matches,coverage={'total':9},source_as_of='2026-12-01')


def test_wide_route_search_is_an_ordered_reopenable_directory():
    snap = release()
    data = result()
    before = deepcopy(data)
    out = discovery_view(data, dict(query='hill'), {}, snap, 'sales')
    assert data == before
    assert out['matches'] == [data['matches'][1]]
    entries = out['route_index']['entries']
    assert [m['position'] for m in entries] == [0,2,3]
    assert [m['local_days'] for m in entries] == [4,5,6]
    assert entries[-1]['unknown_constraints'] == ['start']
    assert entries[-1]['ambiguous_constraints'] == ['season']
    assert entries[1]['lexical_score'] == 7
    assert out['coverage'] == data['coverage']
    assert 'pitch' not in json.dumps(out) and 'inventory' not in json.dumps(out)
    assert [m['id'] for m in _previous_candidates(out)] == ['a','k','b','c']
    assert len(json.dumps(out)) < len(json.dumps(data)) / 4


def test_route_limit_without_access_keeps_the_only_available_evidence():
    data = result()
    assert discovery_view(data, dict(query='hill'), {}, {'config':{'tools':[]}}, 'sales') == data


def test_no_days_for_unproven_claims_or_search_noise():
    snap = release()
    data = result()
    data['matches'][0]['entity']['duration_days']['state'] = 'inferred'
    seen = discovery_view(data, dict(query='hill'), {}, snap, 'sales')
    assert 'local_days' not in seen['route_index']['entries'][0]
    data = result()
    for m in data['matches']:
        m['lexical_score'] = 0
    noise = discovery_view(data, dict(query='unmatched'), {}, snap, 'sales')
    assert not any('local_days' in m for m in noise['route_index']['entries'])
    assert 'topic_evidence' in noise


@pytest.mark.parametrize('scope,state,source,expected',[
    ('local_itinerary','known','customer_event',True),
    ('local_itinerary','inferred','customer_event',False),
    ('whole_trip','known','customer_event',False),
    ('local_itinerary','known','business_document',False),
])
def test_separate_calendar_counts_from_requested_stay(scope,state,source,expected):
    trip = allowance(5,state,scope,source)
    before = deepcopy(trip)
    calculation = {'status':'success','operation':'difference','inclusive_calendar_days':8}
    data = service_evidence('calculate_dates',{},calculation,trip,{})
    assert ('local_request' in data) is expected and trip == before
    if expected:
        context = data['local_request']
        assert context['calendar_inclusive_only'] == 8
        assert context['guest_stated_local_days'] == 5
        assert context['guest_event_id'] == 'g' and context['guest_words'] == 'Five days in the region'
        assert context['available_route_days_confirmed_by_calculation'] is None
        assert context['service_start_confirmed_by_calculation'] is False
    else:
        assert local_request(trip) is None


def test_display_scope_distinguishes_bands_from_handling_service():
    terms = {'excluded': {'state':'documented','facts':[
        {'value':'lunch','status':'approved','audience':'customer'}]},
        'included': {'state':'unknown','facts':[]}}
    bands = [dict(group_type='shared',party_min=2,party_max=2,amount='450.00',
                  valid_from=a, valid_until=b) for a,b in (
                      ('2027-03-01','2027-03-20'),('2027-09-20','2027-10-15'))]
    quote = {'conditional_offers':bands, 'fare_coverage':terms}
    raw = dict(status='success', kind='quote', quote_source_id='t', quotation=quote)
    out = model_tool_result('present',{'kind':'quote'},raw)
    scope = out['displayed_fare_scope']
    assert [d['valid_until'] for d in scope['separate_bands']] == ['2027-03-20','2027-10-15']
    assert scope['on_card'] == ['excluded'] and not scope['other_services_confirmed_by_price']
    assert '450.00' not in json.dumps(out)
    assert 'displayed_fare_scope' not in model_tool_result('present',{'kind':'quote'},dict(raw, already_presented=True))
    assert displayed_fare_scope({'fare_coverage':{'excluded':{'state':'unknown'}}}) is None


def test_public_required_args_precede_optional_variants_without_defaults():
    schema = schemas(['update_trip'])[0]['function']['parameters']
    assert list(schema['properties'])[:4] == schema['required'] == ['field','state','source_id','quote']
    assert 'default' not in schema['properties']['state']
