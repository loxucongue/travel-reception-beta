from copy import deepcopy
from datetime import date
import json

from beta.catalog_actions import Quote
from beta.catalog_service import CatalogService
from test_reference_prices import graph


def call(g, **changes):
    args = dict(product_id='r', departure='2027-03-10', party_size=None,
                children=None, group_type=None)
    args.update(changes)
    return CatalogService(g, today=date(2026, 12, 5)).quote(**args)


def test_recorded_range_filters_bands_without_choosing_a_customer_count():
    g=graph()
    template=g.prices[0]
    g.prices=[template.model_copy(update={'id':f'p{n}','party_min':n,'party_max':n},deep=True)
              for n in range(1,7)]
    g.entities[0].offer_ids=[p.id for p in g.prices]
    original=deepcopy(g.model_dump(mode='json'))
    result=call(g,party_bounds={'min':2,'max':3})
    assert {v['offer_id'] for v in result['conditional_references']}=={'p2','p3'}
    assert result['query_party_bounds']=={'min':2,'max':3}
    assert result['customer_total_computed'] is False
    assert all('scenario_total' not in v for v in result['conditional_references'])
    assert 'party_size' in result['unresolved_customer_inputs']
    assert g.model_dump(mode='json')==original


def test_range_intersection_preserves_original_band_conditions_and_open_bounds():
    g=graph()
    for bounds in ({'min':3},{'max':3}):
        result=call(g,party_bounds=bounds)
        assert len(result['conditional_references'])==1
        condition=result['conditional_references'][0]['applies_when']
        assert condition['party_min']==2 and condition['party_max']==6
    assert call(g,party_bounds={'min':7})['quote_kind']=='unpriced'
    assert call(g,party_bounds={'min':2,'max':3},children=1)['quote_kind']=='unpriced'


def test_unknown_customer_inputs_return_scoped_bands_not_invented_totals():
    g = graph(); original = deepcopy(g.model_dump(mode='json'))
    result = call(g)
    assert result['status'] == 'success'
    assert result['offers'] == result['references'] == []
    offer = result['conditional_references'][0]
    assert offer['amount'] == '7580'
    assert offer['applies_when']['party_min'] == 2
    assert offer['applies_when']['party_max'] == 6
    assert offer['applies_when']['children'] == 0
    assert all(k not in offer for k in ('total', 'reference_total', 'party_size'))
    assert 'scenario_total' not in offer
    assert result['unresolved_customer_inputs'] == ['party_size', 'children', 'group_type']
    assert g.model_dump(mode='json') == original
    assert 'PRIVATE' not in json.dumps(result)
    assert Quote(product_id='r').party_size is None


def test_known_children_and_party_constraints_cannot_use_adult_reference():
    assert not call(graph(), children=1)['conditional_references']
    assert not call(graph(), party_size=7)['conditional_references']
    assert not call(graph(), group_type='private')['conditional_references']


def test_empty_quote_is_unpriced_for_exact_and_conditional_queries():
    for query in ({'party_size':3,'children':1},
                  {'party_size':3,'children':1,'group_type':'shared'},
                  {'party_size':7}, {'group_type':'private'}):
        result=call(graph(),**query)
        assert result['quote_kind']=='unpriced'
        assert result['status']=='insufficient_data'
        assert not any(result.get(key) for key in
            ('offers','references','conditional_offers','conditional_references'))
        assert result['missing_details']
    # This is outcome metadata, not a ban on useful conditional prices.
    assert call(graph())['quote_kind']=='conditional_price_bands'
    assert call(graph(),party_size=2,children=0,group_type='shared')['quote_kind']=='unconfirmed_reference'


def test_conditional_missing_business_data_keeps_reason_separate_from_customer_inputs():
    absent=call(graph(),party_size=5,group_type='private')
    assert absent['unresolved_customer_inputs']==['children']
    assert absent['missing_details'][0]['field']=='applicable_recorded_price_band'
    assert absent['missing_details'][0]['origin']=='catalogue_data'
    assert absent['status']=='insufficient_data' and absent['booking'] is False
    unreviewed=call(graph(reference_terms=None))
    assert any(d['field']=='reference_terms_review' for d in unreviewed['missing_details'])


def test_internal_expired_unreviewed_and_unmet_prerequisites_stay_out():
    for patch in ({'audience':'internal'}, {'status':'imported'},
                  {'valid_from':'2025-01-01','valid_until':'2025-12-31'},
                  {'reference_terms':None}):
        assert not call(graph(**patch))['conditional_references']


def test_known_inputs_keep_existing_arithmetic_and_no_inferred_notes():
    result = call(graph(), party_size=2, children=0, group_type='shared')
    assert result['references'][0]['reference_total'] == '15160'
    assert result['unresolved_customer_inputs'] == []


def test_known_count_does_not_turn_probe_assumptions_into_a_family_total():
    for query in ({'party_size':5}, {'party_size':5,'children':0},
                  {'party_size':5,'group_type':'shared'}):
        result = call(graph(), **query)
        offer = result['conditional_references'][0]
        assert offer['amount'] == '7580'
        assert result['unresolved_customer_inputs']
        assert result['customer_total_computed'] is False
        assert all(k not in offer for k in ('total','reference_total','scenario_total'))
    assert not call(graph(), party_size=5, children=1)['conditional_references']
    exact = call(graph(), party_size=5, children=0, group_type='shared')
    assert exact['references'][0]['reference_total'] == '37900'


def test_retail_bands_keep_distinct_party_conditions_and_prerequisites():
    from test_price_prerequisites import graph as protected_graph
    g = protected_graph()
    result = call(g, departure='2027-10-10')
    assert result['status'] == 'needs_customer_confirmation'
    assert result['conditional_offers'] == []
    assert result['customer_prerequisites']
    g.prices[0].prerequisites = []
    g.prices[0].party_max = 3
    larger = g.prices[0].model_copy(deep=True)
    larger.id = 'four-plus'; larger.party_min = 4; larger.party_max = 6
    larger.amount = larger.amount - 200
    g.prices.append(larger)
    result = call(g, departure='2027-10-10', children=0, group_type='shared')
    assert {p['amount'] for p in result['conditional_offers']} == {'7300', '7100'}
    assert {p['applies_when']['party_min'] for p in result['conditional_offers']} == {1, 4}
    assert result['unresolved_customer_inputs'] == ['party_size']
    assert all('total' not in p for p in result['conditional_offers'])
    # Same amount or party count must not hide which service type was priced.
    exact = call(g, departure='2027-10-10', party_size=4, children=0, group_type='shared')
    assert exact['offers'][0]['group_type'] == 'shared'
    assert exact['offers'][0]['party_min'] == 4
    assert exact['offers'][0]['party_max'] == 6
