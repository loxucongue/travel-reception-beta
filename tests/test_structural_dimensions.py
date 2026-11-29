from beta.catalog import Catalog, Entity, CatalogFact
from beta.catalog_service import CatalogService


def service():
    return CatalogService(Catalog(entities=[Entity(
        id=state, kind='experience', names={'en': state}, source_version='1',
        status='approved', evidence=[{'source_id': 'source', 'source_kind': 'business_document'}],
        independent_sale=state, combination=state)
        for state in ('allowed', 'not_allowed', 'unknown')]))


def test_conditions_are_discoverable_readable_and_comparable():
    s = service()
    found = s.search('', ['experience'], [], {}, {})
    assert all({'independent_sale', 'combination'} <= set(x['available_dimensions']) for x in found['matches'])
    for key in ('independent_sale', 'combination'):
        read = s.read(['unknown'], [key])['items'][0]
        assert read['unknown_dimensions'] == []  # Supported field with unknown value.
        assert read['structural_dimensions'][key]['state'] == 'unknown'
        assert read['structural_dimensions'][key]['value'] is None
        compared = s.compare(['allowed', 'not_allowed', 'unknown'], [key])['options']
        assert [x['dimensions'][key]['value'] for x in compared] == ['allowed', 'not_allowed', None]
        assert compared[-1]['dimensions'][key] == read['structural_dimensions'][key]
        cards = s.present(['allowed', 'not_allowed', 'unknown'], {}, 'comparison', [key])['cards']
        assert [c['details'][key] for c in cards] == [x['dimensions'][key] for x in compared]


def test_exact_filters_keep_unknown_conditions_without_treating_them_as_allowed():
    s = service()
    for key in ('independent_sale', 'combination'):
        matches = s.search('', ['experience'], [], {key: 'allowed'}, {})['matches']
        assert {x['entity']['id'] for x in matches} == {'allowed', 'unknown'}
        assert next(x for x in matches if x['entity']['id'] == 'unknown')['unknown_constraints'] == [key]
        assert s.search('', ['experience'], [], {}, {key: 'allowed'})['matches'][0]['entity']['id'] == 'allowed'


def test_comparison_preserves_source_qualifications_with_structural_state():
    graph = service().catalog
    graph.entities[0].facts.append(CatalogFact(id='qualification', key='independent_sale',
        value='Subject to the documented supplier arrangement', audience='customer', status='approved',
        evidence=[{'source_id': 'source', 'source_kind': 'business_document'}]))
    result = CatalogService(graph).compare(['allowed', 'unknown'], ['independent_sale'])
    condition = result['options'][0]['dimensions']['independent_sale']
    assert condition['value'] == 'allowed'
    assert condition['items'][0]['fact_id'] == 'qualification'
    assert condition['items'][0]['evidence'][0]['source_id'] == 'source'
    card = CatalogService(graph).present(['allowed'], {}, 'recommendation', ['independent_sale'])['cards'][0]
    assert card['details']['independent_sale'] == condition
