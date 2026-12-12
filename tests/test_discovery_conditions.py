from copy import deepcopy
from datetime import date
import json

from beta.catalog import CatalogFact, PriceCalculation
from beta.catalog_service import CatalogService
from test_price_prerequisites import graph, E


def test_discovery_carries_scoped_conditions_without_filtering_unknowns_or_internal_data():
    g = graph()
    g.entities[0].facts = [CatalogFact(id='schedule', key='operating_conditions',
        value={'documented_conditions': {'years': [2027], 'unavailable_ranges': [['03-11','04-30']]}},
        evidence=[E], audience='customer', status='approved', scope={'product_ids':['r']})]
    private = g.entities[0].facts[0].model_copy(deep=True)
    private.id = 'private'; private.audience = 'internal'; private.value = 'SECRET'
    g.entities[0].facts.append(private)
    other = g.entities[0].model_copy(deep=True); other.id='unknown'; other.facts=[]; other.offer_ids=[]
    g.entities.append(other)
    before = deepcopy(g.model_dump(mode='json'))
    result = CatalogService(g, today=date(2026,12,5)).search('', ['route'], [], {}, {})
    matches = {m['entity']['id']:m for m in result['matches']}
    condition = matches['r']['planning_conditions']['operating_conditions'][0]
    assert condition['value']['documented_conditions']['unavailable_ranges'] == [['03-11','04-30']]
    assert condition['scope']['product_ids'] == ['r']
    assert condition['evidence'][0]['source_id'] == E['source_id']
    assert matches['unknown']['planning_conditions']['operating_conditions'] == []
    assert 'SECRET' not in json.dumps(result)
    assert 'PRIVATE' not in json.dumps(result)
    assert g.model_dump(mode='json') == before


def test_discount_trace_has_exact_band_scope_not_a_general_threshold():
    g=graph();p=g.prices[0];p.prerequisites=[];p.party_min=4;p.party_max=5
    p.calculation=PriceCalculation(base_amount='7500',adjustments=[{'label':'party discount','amount':'-200'}],
        evidence=[E],status='approved')
    result=CatalogService(g,today=date(2026,12,5)).quote('r','2027-10-10',5,0,'shared')
    calculation=result['offers'][0]['calculation']
    assert calculation['applies_to']=={'product_id':'r','offer_id':p.id,'group_type':'shared',
        'party_min':4,'party_max':5,'children':0,'valid_from':'2027-10-10','valid_until':'2027-10-10'}
    assert calculation['adjustments'][0]['amount']=='-200'
    assert result['offers'][0]['total']=='36500'


def test_quote_preserves_source_zero_rows_but_explains_only_effective_adjustments():
    g=graph()
    p=g.prices[0]
    p.prerequisites=[]
    p.party_min=4
    p.party_max=5
    p.calculation=PriceCalculation(base_amount='7500',adjustments=[
        {'label':'unrelated optional charge','amount':'0.00'},
        {'label':'party discount','amount':'-200'}],evidence=[E],status='approved')
    offer=CatalogService(g,today=date(2026,12,5)).quote('r','2027-10-10',5,0,'shared')['offers'][0]
    assert len(p.calculation.adjustments)==2
    assert [a['amount'] for a in offer['calculation']['adjustments']]==['-200']
    assert offer['total']=='36500'
