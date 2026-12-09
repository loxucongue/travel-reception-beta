from copy import deepcopy
from datetime import date
import pytest
from beta.catalog import Catalog, CatalogFact, Entity
from beta.catalog_service import CatalogService

E = [{'source_id': 'business', 'source_kind': 'business_document'}]


def graph():
    facts = [CatalogFact(id='included', key='included', value='4 nights, four-diamond accommodation',
                        qualifier_fact_ids=['rating'], evidence=E, audience='customer', status='approved'),
             CatalogFact(id='rating', key='accommodation_spec', value={'rating_authority': 'unknown', 'star_equivalence': 'unknown'},
                        evidence=E, audience='customer', status='approved')]
    route = Entity(id='route', kind='route', names={'en':'Route'}, evidence=E, status='approved', source_version='1', facts=facts)
    other = route.model_copy(deep=True, update={'id':'other'})
    return Catalog(entities=[route, other]).model_dump(mode='json')


def test_focused_read_compare_and_display_keep_qualifier_next_to_claim():
    g = graph(); before = deepcopy(g); service = CatalogService(g)
    f = service.read(['route'], ['included'])['items'][0]['facts'][0]
    assert f['qualifying_facts'][0]['value']['star_equivalence'] == 'unknown'
    assert f['qualifying_facts'][0]['evidence'][0]['source_id'] == 'business'
    compared = service.compare(['route', 'other'], ['included'])
    assert compared['options'][0]['dimensions']['included']['items'][0]['qualifying_facts'] == f['qualifying_facts']
    displayed = service.present(['route'], {}, 'recommendation', ['included'])
    assert displayed['cards'][0]['details']['included']['items'][0]['qualifying_facts'] == f['qualifying_facts']
    assert g == before


@pytest.mark.parametrize('change', [{'audience':'internal'}, {'status':'conflict'},
    {'valid_until':'2026-01-01'}, {'scope':{'service_modes':['private_mode']}}])
def test_unavailable_condition_never_exposes_unqualified_parent_or_private_value(change):
    g = graph(); g['entities'][0]['facts'][1].update(change)
    g['entities'][0]['facts'][1]['value'] = 'PRIVATE_OR_INAPPLICABLE_CONDITION'
    item = CatalogService(g, today=date(2026,12,9), mode='sales').read(['route'], ['included'])['items'][0]
    assert item['facts'] == []
    assert 'included' in item['unknown_dimensions']
    assert 'PRIVATE_OR_INAPPLICABLE_CONDITION' not in str(item)


@pytest.mark.parametrize('broken', ['missing', 'cycle', 'duplicate'])
def test_invalid_qualification_graph_is_rejected(broken):
    g = graph(); fs = g['entities'][0]['facts']
    if broken == 'missing': fs[0]['qualifier_fact_ids'] = ['outside-product']
    elif broken == 'cycle': fs[1]['qualifier_fact_ids'] = ['included']
    else: fs[0]['qualifier_fact_ids'] = ['rating','rating']
    with pytest.raises(ValueError): Catalog.model_validate(g)
