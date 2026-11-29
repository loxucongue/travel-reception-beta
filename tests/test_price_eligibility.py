from datetime import date
import pytest
from beta.catalog import Catalog, CatalogPrice, CatalogFact, Entity
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release, default_configuration

E = {'source_id': 'approved-price-sheet', 'source_kind': 'business_document'}


def graph(**conditions):
    return Catalog(entities=[Entity(id='r', kind='route', names={'zh':'西藏'}, supplier_id='s',
        evidence=[E], source_version='v1', status='approved')], prices=[CatalogPrice(
        id='p', product_id='r', supplier_id='s', audience='customer', kind='retail',
        amount='12780', unit='person', valid_from='2027-03-20', valid_until='2027-04-10',
        party_min=1, party_max=3, group_type='shared', status='approved', evidence=[E],
        eligibility={'evidence':[E], 'status':'approved', **conditions})])


def quote(catalog, departure, today=date(2027, 2, 1)):
    return CatalogService(catalog, today).quote('r', departure, 2, 0, 'shared')


def test_valid_departure_computes_without_repeated_discount():
    result=quote(graph(weekdays=[4,5,6,0], minimum_notice_days=30), '2027-03-20')
    assert result['status']=='success'
    assert result['offers'][0]['total']=='25560'
    assert not result['booking']


def test_notice_exact_boundary_and_wrong_weekday():
    g=graph(minimum_notice_days=30)
    assert quote(g,'2027-03-20',date(2027,2,18))['status']=='success'
    assert quote(g,'2027-03-20',date(2027,2,19))['inapplicable'][0]['reasons']==['minimum_notice_days']
    assert quote(graph(weekdays=[0]),'2027-03-20')['inapplicable'][0]['reasons']==['departure_weekday']


def test_excluded_date_and_unknown_date_are_distinct():
    assert quote(graph(excluded_dates=['2027-03-20']),'2027-03-20')['status']=='not_applicable'
    assert quote(graph(),None)['missing']==['departure_date']


def test_unapproved_eligibility_never_executes_or_publishes():
    g=graph(status='imported')
    assert quote(g,'2027-03-20')['missing']==['approved_price_eligibility']
    with pytest.raises(ValueError,match='eligibility'):
        compile_catalog_release(default_configuration('c'),g.model_dump(mode='json'))


def test_unstructured_conditions_still_require_review():
    g=graph()
    g.prices[0].conditions.append(CatalogFact(
        id='special', key='exception',value='Holiday price pending',evidence=[E]))
    assert quote(g,'2027-03-20')['missing']==['conditional_price_confirmation']
