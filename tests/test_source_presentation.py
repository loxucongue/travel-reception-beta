import json
from beta.catalog_service import CatalogService
from beta.catalog import Catalog, Entity, CatalogFact
from scripts.tibet_diagnostic import diagnostic_catalog


def test_selected_itinerary_is_copied_with_unknown_transport_not_inferred():
    service = CatalogService(diagnostic_catalog())
    expected = service.read(['peach_9d_2027'], ['itinerary'])['items'][0]
    card = service.present(['peach_9d_2027'], {}, 'itinerary', ['itinerary', 'missing'])['cards'][0]
    assert card['details']['itinerary'] == expected['itinerary']
    assert len(card['details']['itinerary']['days']) == 9
    assert card['details']['missing'] == {'state': 'unknown', 'value': None}
    assert '巴松措' in json.dumps(card['details']['itinerary'], ensure_ascii=False)
    assert card['applicable_rules'] == expected['applicable_rules']
    assert service.present(['peach_9d_2027'], {}, 'recommendation')['cards'][0]['details'] == {}


def test_fact_projection_keeps_multiple_values_and_excludes_internal_unreviewed():
    evidence = [{'source_id': 'source', 'source_kind': 'business_document'}]
    facts = [CatalogFact(id='one', key='hotel', value='Hotel A', audience='customer', status='approved', evidence=evidence),
             CatalogFact(id='two', key='hotel', value='Subject to confirmation', audience='customer', status='approved', evidence=evidence),
             CatalogFact(id='secret', key='hotel', value='Internal cost 123', audience='internal', status='approved', evidence=evidence),
             CatalogFact(id='pending', key='hotel', value='Unreviewed promise', audience='customer', status='imported', evidence=evidence)]
    service = CatalogService(Catalog(entities=[Entity(id='a', kind='route', names={'en':'A'}, status='approved',
        source_version='1', evidence=evidence, facts=facts)]))
    card = service.present(['a'], {'a': 'My suggestion'}, 'recommendation', ['hotel'])['cards'][0]
    assert [f['value'] for f in card['details']['hotel']['items']] == ['Hotel A', 'Subject to confirmation']
    assert all(f['evidence'] for f in card['details']['hotel']['items'])
    assert card['reason'] == 'My suggestion'
    assert card['field_provenance']['reason']['verified'] is False
    assert 'Internal cost' not in json.dumps(card)
    assert 'Unreviewed promise' not in json.dumps(card)
