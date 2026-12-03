from copy import deepcopy
import pytest
from beta.operating_dates import check_operating_date
from beta.catalog import Catalog, Entity, CatalogFact
from beta.catalog_actions import read_call


def fact(**overrides):
    return {'id':'conditions','evidence':[{'source_id':'source','source_kind':'business_document'}],
        'value':{'documented_conditions':{'years':[2027],'holiday_ranges':[['09-25','10-14']],
            'unavailable_ranges':[],'advisor_months':[],**overrides}}}


@pytest.mark.parametrize('day,matched',[('2027-09-24',False),('2027-09-25',True),
    ('2027-10-08',True),('2027-10-14',True),('2027-10-15',False)])
def test_product_holiday_bounds_are_inclusive_not_public_holiday(day,matched):
    result=check_operating_date([fact()],day)
    assert bool(result['matches']) is matched
    assert result['status']=='success'
    assert result['price_confirmed'] is False and result['inventory_confirmed'] is False


def test_unknown_and_nonapplicable_years_are_not_normal_price():
    assert check_operating_date([fact()],'2028-10-08')['status']=='insufficient_data'
    assert check_operating_date([fact(years=[])],'2027-10-08')['matches']==[]
    assert check_operating_date([],'2027-10-08')['unknown']
    result=check_operating_date([fact(unavailable_ranges=None)],'2027-10-08')
    assert result['status']=='insufficient_data' and result['matches']
    malformed=fact();malformed['value']='Unstructured supplier prose'
    assert check_operating_date([malformed],'2027-10-08')['status']=='insufficient_data'


def test_wrapped_range_and_invalid_calendar_keep_evidence():
    assert check_operating_date([fact(holiday_ranges=[['12-20','01-10']])],'2027-01-01')['matches']
    result=check_operating_date([fact(holiday_ranges=[['02-30','03-01']])],'2027-02-01')
    assert result['unknown'][0]['reason']=='invalid_condition'
    assert result['evidence']
    with pytest.raises(ValueError):check_operating_date([fact()],'2027-02-29')


def test_read_tool_applies_each_product_scope_without_mutation():
    entities=[]
    for product,ranges in [('a',[['09-25','10-14']]),('b',[])]:
        f=fact(holiday_ranges=ranges)
        entities.append(Entity(id=product,kind='route',names={'en':product},status='approved',
            source_version='1',evidence=f['evidence'],facts=[CatalogFact(**f,key='operating_conditions',
            audience='customer',status='approved',scope={'product_ids':[product]})]))
    snapshot={'config':{'tools':['read_catalog']},'catalog':Catalog(entities=entities).model_dump(mode='json')}
    before=deepcopy(snapshot)
    result=read_call(snapshot,'read_catalog',{'ids':['a','b'],'dimensions':['duration_days'],'departure':'2027-10-08'})
    assert result['items'][0]['departure_check']['matches']
    assert result['items'][1]['departure_check']['matches']==[]
    assert snapshot==before
    assert 'departure_check' not in read_call(snapshot,'read_catalog',{'ids':['a']})['items'][0]
