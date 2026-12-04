from datetime import date

import pytest

from beta.catalog import Catalog, CatalogPrice, Entity
from beta.catalog_actions import Quote
from beta.catalog_service import CatalogService


E = {'source_id': 'price-sheet', 'source_kind': 'business_document'}


def service(today=date(2027, 1, 1)):
    route=Entity(id='r',kind='route',names={'en':'Route'},supplier_id='s',
                 evidence=[E],source_version='1',status='approved')
    prices=[]
    for name,start,end,amount in [('winter','2027-02-01','2027-02-28',100),
                                  ('autumn','2027-09-01','2027-10-31',200)]:
        prices.append(CatalogPrice(id=name,product_id='r',supplier_id='s',
            amount=amount,unit='person',currency='CNY',party_min=2,party_max=4,
            group_type='shared',valid_from=start,valid_until=end,status='approved',
            audience='customer',kind='retail',evidence=[E],
            eligibility={'status':'approved','evidence':[E],'weekdays':[1],
                         'minimum_notice_days':30,'excluded_dates':['2027-09-28','2027-10-05','2027-10-12']}))
    return CatalogService(Catalog(entities=[route],prices=prices),today=today)


def test_month_window_filters_irrelevant_fare_and_calculates_eligible_dates():
    r=service().quote('r','',2,0,'shared',departure_window={'start':'2027-09-01','end':'2027-09-30'})
    assert len(r['offers'])==1 and r['offers'][0]['offer_id']=='autumn'
    assert r['offers'][0]['eligible_departure_dates']==['2027-09-07','2027-09-14','2027-09-21']
    assert r['offers'][0]['total']=='400'
    assert r['offers'][0]['departure']=='' and r['offers'][0]['reference_only']
    assert r['quote_kind']=='window_reference' and r['booking'] is False
    assert r['unresolved_customer_inputs']==['departure_date']


def test_empty_or_partially_available_window_does_not_invent_a_fare():
    r=service().quote('r','',2,0,'shared',departure_window={'start':'2027-10-01','end':'2027-10-14'})
    assert not r['offers'] and r['status']=='not_applicable'
    r=service(date(2027,8,20)).quote('r','',2,0,'shared',departure_window={'start':'2027-09-01','end':'2027-09-30'})
    assert r['offers'][0]['eligible_departure_dates']==['2027-09-21']
    assert not service().quote('r','',2,1,'shared',departure_window={'start':'2027-09-01','end':'2027-09-30'})['offers']


@pytest.mark.parametrize('window', [
    {'start':'2027-10-01','end':'2027-09-01'},
    {'start':'2027-01-01','end':'2029-01-01'},
    {'start':'2027-02-30','end':'2027-03-01'},
])
def test_window_has_bounded_valid_calendar_input(window):
    with pytest.raises(ValueError):
        Quote(product_id='r',departure_window=window,party_size=2,children=0,group_type='shared')


def test_exact_date_and_window_are_not_silently_combined():
    with pytest.raises(ValueError):
        Quote(product_id='r',departure='2027-09-07',departure_window={'start':'2027-09-01','end':'2027-09-30'},
              party_size=2,children=0,group_type='shared')
