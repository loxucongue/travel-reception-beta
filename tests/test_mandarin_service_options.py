from copy import deepcopy
import pytest
from beta.catalog_service import CatalogService
from scripts.advisor_mandarin_options_20261211 import (
    PRODUCTS, SOURCE_ID, SECTION, QUOTE, OBJECT_ID, FACT_ID, restore_mandarin_options,
)


def fixture():
    ev = [{'source_id': SOURCE_ID, 'pointer': '3-s1', 'sha256': 'a'*64,
           'source_kind': 'business_document'}]
    entities = [{'id': 'tibet', 'kind': 'destination', 'names': {'zh': '西藏'},
                 'status': 'approved', 'source_version': '1', 'evidence': ev}]
    for id in PRODUCTS | {'other-private-product'}:
        entities.append({'id': id, 'kind': 'route', 'names': {'en': id},
                         'supplier_id': 'china2go', 'destination_ids': ['tibet'],
                         'status': 'approved', 'source_version': '1', 'evidence': deepcopy(ev)})
    return {'entities': entities, 'prices': [], 'introductions': []}, [
        {'id': SECTION, 'text': '中文導遊，4位以上 '+QUOTE}]


def test_source_option_is_readable_on_only_the_reviewed_products_in_both_modes():
    graph, sections = fixture(); before = deepcopy(graph)
    candidate, changes = restore_mandarin_options(graph, sections)
    assert graph == before and len(changes) == 6
    assert candidate['prices'] == graph['prices']
    assert next(e for e in candidate['entities'] if e['id'] == OBJECT_ID)['facts'][0]['evidence'][0]['quote'] == QUOTE
    for mode in ('sales', 'platform'):
        service = CatalogService(candidate, mode=mode)
        for id in PRODUCTS:
            facts = service.read([id], dimensions=['service_options'])['items'][0]['facts']
            assert len(facts) == 1 and facts[0]['id'] == FACT_ID
            assert facts[0]['value']['party_min'] == 4
            assert facts[0]['evidence'][0]['pointer'] == SECTION
            assert facts[0]['value']['unknown'] == ['applicable fare', 'actual available dates', 'individual itinerary changes']
        assert service.read(['other-private-product'], dimensions=['service_options'])['items'][0]['facts'] == []
        assert service.read([OBJECT_ID])['items'][0]['facts']


@pytest.mark.parametrize('change', ['source', 'hash', 'target', 'duplicate'])
def test_changed_or_ambiguous_input_needs_new_review(change):
    graph, sections = fixture()
    if change == 'source': sections[0]['text'] = 'changed'
    if change == 'hash': graph['entities'][0]['evidence'][0]['sha256'] = 'b'*64
    if change == 'target': graph['entities'] = [e for e in graph['entities'] if e['id'] != sorted(PRODUCTS)[0]]
    if change == 'duplicate': graph, _ = restore_mandarin_options(graph, sections)
    with pytest.raises(ValueError): restore_mandarin_options(graph, sections)
