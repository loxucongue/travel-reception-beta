from datetime import date
import json

import pytest

from beta.catalog import Catalog, CatalogPrice, Entity, ReferencePriceTerms, customer_catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_service import CatalogService

E = {'source_id':'supplier-sheet','source_kind':'business_document','quote':'PRIVATE adjacent text'}


def graph(**patch):
    route=Entity(id='r',kind='route',names={'zh':'线路'},supplier_id='s',source_version='1',
                 offer_ids=['reference'],status='approved',evidence=[E])
    price=CatalogPrice(id='reference',product_id='r',supplier_id='s',audience='customer',
        kind='reference',amount='7580',unit='person',party_min=2,party_max=6,
        group_type='shared',children='separate_quote',evidence=[E],status='approved',
        reference_terms={'description':'Standard 8 days, adults sharing a twin room; no additional discount.',
            'months':[1,2,3,4,5,6,9,10,11,12], 'exclusions':['Supplier holiday periods; children; custom itineraries'],
            'unconfirmed':['Price year and supplier holiday calendar'], 'evidence':[E],'status':'approved'})
    price=CatalogPrice.model_validate({**price.model_dump(mode='json'),**patch})
    return Catalog(entities=[route],prices=[price])


def quote(g=None, day='2027-03-10', party=2, children=0, group='shared', window=None, today=date(2026,12,5)):
    return CatalogService(g or graph(),today=today).quote('r',day,party,children,group,window)


def test_reference_is_useful_without_inventing_a_price_year_or_confirming_date():
    result=quote()
    assert result['status']=='success' and result['quote_kind']=='unconfirmed_reference'
    assert result['offers']==[] and result['requires_confirmation'] and not result['booking']
    assert result['unresolved_customer_inputs']==[] and result['missing']==[]
    ref=result['references'][0]
    assert ref['reference_total']=='15160' and 'total' not in ref
    assert ref['date_applicability']=='not_confirmed' and ref['validity_state']=='year_unconfirmed'
    assert ref['valid_from'] is None and ref['valid_until'] is None
    assert ref['excluded_conditions'] and ref['unconfirmed_conditions']
    assert 'PRIVATE' not in json.dumps(result)
    assert customer_catalog(graph(),date(2026,12,5))[0]['offer_ids']==['reference']


@pytest.mark.parametrize('day,party,children,group',[
    ('2027-07-10',2,0,'shared'),('2027-03-10',1,0,'shared'),('2027-03-10',7,0,'shared'),
    ('2027-03-10',3,1,'shared'),('2027-03-10',2,0,'private'),('2025-03-10',2,0,'shared')])
def test_references_do_not_cross_known_applicability(day,party,children,group):
    assert not quote(day=day,party=party,children=children,group=group).get('references')


@pytest.mark.parametrize('patch',[
    {'audience':'internal'}, {'status':'imported'}, {'status':'conflict'}, {'status':'retired'},
    {'reference_terms':None}, {'amount':None}, {'party_max':None}, {'unit':'unknown'},
    {'valid_from':'2027-01-01'}, {'valid_from':'2026-01-01','valid_until':'2026-06-30'},
    {'conditions':[{'id':'unreviewed','key':'restriction','value':'Extra confirmation','evidence':[E]}]},
    {'eligibility':{'minimum_notice_days':30,'evidence':[E],'status':'approved'}},
    {'calculation':{'base_amount':'7580','evidence':[E],'status':'approved'}}])
def test_unreviewed_internal_expired_or_unconverted_conditions_are_not_exposed(patch):
    assert quote(graph(**patch))['references']==[]


def test_reference_review_required_and_cannot_be_relabelled_as_retail():
    g=graph();g.prices[0].reference_terms.status='imported'
    assert quote(g)['references']==[]
    assert quote(g)['missing']==['reference_terms_review']
    with pytest.raises(ValueError,match='reference_terms'):
        compile_catalog_release(default_configuration('c'),g.model_dump(mode='json'))
    with pytest.raises(ValueError,match='retail'):
        graph(kind='retail')
    for months in ([0],[13],[2,2],[True],['2']):
        with pytest.raises(ValueError):
            ReferencePriceTerms.model_validate({**graph().prices[0].reference_terms.model_dump(),'months':months})


def test_unknown_child_fare_is_a_catalogue_gap_not_a_request_for_more_dates():
    result=quote(children=1)
    assert result['missing']==['child_price'] and result['unresolved_customer_inputs']==[]
    assert result['missing_details'][0]['origin']=='catalogue_data'


def test_window_returns_both_seasons_without_selecting_lowest_or_confirming_holiday():
    g=graph();high=g.prices[0].model_copy(deep=True)
    high.id='high';high.amount=high.amount+1400;high.reference_terms.months=[7,8]
    g.prices.append(high)
    r=quote(g,day='',window={'start':'2027-06-28','end':'2027-07-03'})
    assert {p['amount'] for p in r['references']}=={'7580','8980'}
    assert all(p['date_applicability']=='not_confirmed' for p in r['references'])
    assert len(quote(g,day='',window={'start':'2027-07-01','end':'2027-07-31'})['references'])==1
    assert len(quote(g,day='')['references'])==2
    dated=graph(valid_from='2027-01-01',valid_until='2027-06-30')
    assert not quote(dated,day='2027-09-01')['references']
    assert quote(dated)['references'][0]['validity_state']=='documented_range'


def test_maximum_date_month_mismatch_does_not_overflow():
    assert not quote(day='9999-07-10')['references']


def test_retail_and_reference_results_keep_separate_amounts():
    g=graph();retail=g.prices[0].model_copy(deep=True)
    retail.id='fare';retail.kind='retail';retail.reference_terms=None
    retail.valid_from=date(2027,1,1);retail.valid_until=date(2027,12,31)
    g.prices.append(retail)
    r=quote(g)
    assert len(r['offers'])==len(r['references'])==1
    assert r['offers'][0]['total']=='15160' and r['references'][0]['reference_total']=='15160'
    assert r['quote_kind']=='dated_fare' and r['requires_confirmation']
