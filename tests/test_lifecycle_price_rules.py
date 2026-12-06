from datetime import date
from decimal import Decimal
from beta.catalog import Catalog, CatalogPrice, CatalogFact, Entity
from beta.catalog_service import CatalogService
from scripts.lifecycle_price_rules import convert_prices
from scripts.lifecycle_price_rules import apply_content_review
import hashlib
import json
import pytest

E={'source_id':'supplier','source_kind':'business_document'}


def graph(conditions,kind='shared'):
    p=CatalogPrice(id='p',product_id='r',supplier_id='s',audience='customer',kind='retail',
        amount=10480,currency='CNY',unit='person',valid_from=date(2027,1,1),valid_until=date(2027,12,31),
        party_min=4,party_max=6,group_type=kind,evidence=[E],status='approved',
        conditions=[CatalogFact(id='c',key='pricing_conditions',value=conditions,evidence=[E])])
    return Catalog(entities=[Entity(id='r',kind='route',names={'en':'r'},source_version='1',supplier_id='s',
        status='approved',evidence=[E],offer_ids=['p'])],prices=[p])


def test_group_arithmetic_and_references_are_converted_once():
    g=graph({'group_pricing':{'discounts_per_person':{'4':200,'5':200,'6':400},
            'private_supplements_per_person':{'4':400,'6':0}},'single_supplement_cny':2400},'private')
    decisions=convert_prices(g);Catalog.model_validate(g.model_dump(mode='json'))
    s=CatalogService(g,today=date(2026,12,4))
    assert s.quote('r','2027-05-01',4,0,'private')['offers'][0]['amount']=='10680'
    assert s.quote('r','2027-05-01',6,0,'private')['offers'][0]['amount']=='10080'
    assert s.quote('r','2027-05-01',5,0,'private')['offers']==[]
    assert s.quote('r','2027-05-01',4,1,'private')['offers']==[]
    assert decisions[0]['original']['conditions']
    assert len(g.financial_terms)==1 and g.financial_terms[0].amount==Decimal(2400)
    before=g.model_dump();convert_prices(g);assert g.model_dump()==before


def test_shared_calculation_does_not_advertise_zero_private_supplement():
    g=graph({'group_pricing':{'discounts_per_person':{'4':200,'5':200,'6':400},
                             'private_supplements_per_person':{'4':400,'6':0}}})
    decisions=convert_prices(g)
    p=next(p for p in g.prices if p.party_min==5)
    assert p.amount==Decimal('10280')
    assert [(a.label,a.amount) for a in p.calculation.adjustments]==[('party discount',Decimal('-200'))]
    assert decisions[0]['original']['conditions'][0]['value']['group_pricing']['private_supplements_per_person']['4']==400


def test_condition_dates_are_enforced_and_ordinary_date_does_not_imply_stock():
    g=graph({'weekday':1,'holiday_ranges':[['09-25','10-14']],
        'unavailable_ranges':[['03-11','04-30']],'advisor_months':[1,2,12]})
    convert_prices(g);s=CatalogService(g,today=date(2026,12,4))
    for d in ('2027-10-05','2027-03-23','2027-12-07','2027-09-08'):
        assert s.quote('r',d,4,0,'shared')['offers']==[]
    r=s.quote('r','2027-09-07',4,0,'shared')
    assert r['offers'][0]['amount']=='10480' and r['booking'] is False


def test_unknown_conditions_and_internal_prices_remain_unexecutable():
    for c in ({'holiday_calendar_unverified':True},{'new_unknown_clause':True},{'advisory':'Confirm with supplier'},
              {'group_pricing':{'unrecognized_adjustment':200}}):
        g=graph(c);before=g.model_dump();convert_prices(g);assert g.model_dump()==before
        assert CatalogService(g,today=date(2026,12,4)).quote('r','2027-09-07',4,0,'shared')['offers']==[]
    g=graph({});g.prices[0].audience='internal';before=g.model_dump();convert_prices(g);assert g.model_dump()==before


def test_quote_keeps_sourced_fare_inclusions_and_exclusions_together():
    g=graph({})
    g.entities[0].facts=[
        CatalogFact(id='breakfast',key='included',value='Breakfast only',audience='customer',status='approved',evidence=[E]),
        CatalogFact(id='lunch',key='excluded',value='Lunch and dinner',audience='customer',status='approved',evidence=[E]),
        CatalogFact(id='internal',key='excluded',value='Supplier margin',audience='internal',status='approved',evidence=[E]),
        CatalogFact(id='draft',key='included',value='All meals',audience='customer',status='imported',evidence=[E])]
    convert_prices(g)
    r=CatalogService(g,today=date(2026,12,4)).quote('r','2027-05-01',4,0,'shared')
    assert r['fare_coverage']['included']['facts'][0]['value']=='Breakfast only'
    assert r['fare_coverage']['excluded']['facts'][0]['value']=='Lunch and dinner'
    assert len(r['fare_coverage']['included']['facts'])==len(r['fare_coverage']['excluded']['facts'])==1
    empty=graph({});convert_prices(empty)
    assert CatalogService(empty,today=date(2026,12,4)).quote('r','2027-05-01',4,0,'shared')['fare_coverage']['included']=={'state':'unknown','facts':[]}


def reviewed_fixture():
    g=graph({})
    f=CatalogFact(id='old-fare',key='price',value='Old base fare. Includes breakfast. Single occupancy costs 300.',
                  audience='customer',status='approved',evidence=[E])
    g.entities[0].facts=[f]
    review={'trial_only':True,'business_approved':False,'entries':[{'product':'r','reason':'Separate incomplete fare prose from typed calculation',
        'retire':[{'id':f.id,'sha256':hashlib.sha256(json.dumps(f.model_dump(mode='json'),ensure_ascii=False,sort_keys=True).encode()).hexdigest()}],
        'facts':[{'id':'breakfast','key':'included','source':f.id,'excerpt':'Includes breakfast.'}],
        'terms':[{'id':'single','kind':'room_supplement','source':f.id,'excerpt':'Single occupancy costs 300.',
                  'amount':300,'currency':'CNY','unit':'person_trip'}]}]}
    return g,review


def test_review_retires_incomplete_prose_preserving_non_fare_terms_and_source():
    g,review=reviewed_fixture();convert_prices(g)
    decisions=apply_content_review(g,review)
    service=CatalogService(g,today=date(2026,12,4))
    result=service.quote('r','2027-05-01',4,0,'shared')
    assert g.entities[0].facts[0].status=='retired'
    assert decisions[0]['originals'][0]['value'].startswith('Old base fare')
    assert result['offers'][0]['amount']=='10480'
    assert result['fare_coverage']['included']['facts'][0]['value']=='Includes breakfast.'
    assert result['financial_terms'][0]['amount']=='300'
    assert result['financial_terms_included_in_total'] is False
    assert all(f['id']!='old-fare' for f in service.entities['r']['facts'])
    assert g.entities[0].facts[-1].evidence[0].quote=='Includes breakfast.'


def test_review_rejects_changed_source_and_invented_excerpts():
    g,review=reviewed_fixture();g.entities[0].facts[0].value='Changed supplier policy'
    with pytest.raises(ValueError,match='source changed'):apply_content_review(g,review)
    g,review=reviewed_fixture();review['entries'][0]['facts'][0]['excerpt']='All meals included'
    with pytest.raises(ValueError,match='source excerpt'):apply_content_review(g,review)
    assert g.entities[0].facts[0].status=='approved'


def test_review_requires_the_exact_replacement_price_before_retiring_prose():
    for mutation in ('missing','changed'):
        g,review=reviewed_fixture()
        price=g.prices[0]
        review['entries'][0]['required_price_records']=[{'id':price.id,'sha256':hashlib.sha256(
            json.dumps(price.model_dump(mode='json'),ensure_ascii=False,sort_keys=True).encode()).hexdigest()}]
        if mutation=='missing':g.prices=[]
        else:price.amount+=1
        with pytest.raises(ValueError,match='replacement price'):apply_content_review(g,review)
        assert g.entities[0].facts[0].status=='approved'


def test_review_does_not_retire_facts_still_used_by_introductions():
    from beta.catalog import Introduction,IntroductionItem
    g,review=reviewed_fixture()
    g.introductions=[Introduction(id='intro',product_id='r',version='1',evidence=[E],
        items=[IntroductionItem(id='one',kind='fact',reference_id='old-fare')])]
    with pytest.raises(ValueError,match='introduction references'):apply_content_review(g,review)


def test_future_financial_terms_follow_requested_travel_dates_not_query_day():
    g,review=reviewed_fixture();convert_prices(g);apply_content_review(g,review)
    s=CatalogService(g,today=date(2026,12,4))
    assert s.quote('r','2027-05-01',4,0,'shared')['financial_terms']
    assert not s.quote('r','2026-12-20',4,0,'shared')['financial_terms']
    assert not s.quote('r',None,4,0,'shared',departure_window={'start':'2028-01-01','end':'2028-01-31'})['financial_terms']
    g.financial_terms[0].audience='internal'
    assert not CatalogService(g,today=date(2026,12,4)).quote('r','2027-05-01',4,0,'shared')['financial_terms']


def test_non_pricing_review_keeps_fact_scope_and_validity_without_price_dependency():
    g,review=reviewed_fixture()
    f=g.entities[0].facts[0];f.valid_from=date(2027,1,1);f.valid_until=date(2027,12,31)
    f.scope.product_ids=['r']
    review['entries'][0]['retire'][0]['sha256']=hashlib.sha256(json.dumps(f.model_dump(mode='json'),ensure_ascii=False,sort_keys=True).encode()).hexdigest()
    review['entries'][0]['terms']=[];g.prices=[];g.entities[0].offer_ids=[]
    apply_content_review(g,review)
    new=g.entities[0].facts[-1]
    assert new.scope.product_ids==['r'] and new.valid_from==date(2027,1,1) and new.valid_until==date(2027,12,31)
    assert not g.financial_terms
