from datetime import date
import pytest
from beta.catalog_actions import DateDifference,read_call,schemas
from beta.presentation_context import fare_path,model_tool_result


def release():
    return dict(catalog=dict(entities=[dict(id='tour',status='approved',kind='route',offer_ids=['fare'])],
                             prices=[dict(id='fare',product_id='tour',kind='retail',status='approved',audience='customer')]),
                config=dict(tools=['quote','calculate_dates']))


@pytest.mark.parametrize('start,hours,first,last',[
    ('2027-01-05',40,'2027-01-06','2027-01-07'),
    ('2027-01-06',40,'2027-01-07','2027-01-08'),
    ('2028-02-28',24,'2028-02-29','2028-02-29'),
    ('2026-12-31',4,'2026-12-31','2027-01-01')])
def test_transit_estimate_is_neither_a_timetable_nor_a_day_count(start,hours,first,last):
    args=dict(start=start,transit_hours=hours)
    result=read_call(release(),'calculate_dates',args)
    view=model_tool_result('calculate_dates',args,result)
    assert (view['earliest_local_date'],view['latest_local_date'])==(first,last)
    assert 'automatic_text_preview' not in view and 'inclusive_calendar_days' not in view
    assert 'calendar_record_id' not in view and 'Unverified' in view['scope']


@pytest.mark.parametrize('kwargs',[dict(end=date.today()),dict(local_days=2),dict(offset_days=-1)])
def test_estimate_and_interval_are_distinct(kwargs):
    with pytest.raises(ValueError):
        DateDifference(start=date.today(),transit_hours=5,**kwargs)


def test_fare_path_exposes_no_private_price_or_unapproved_offer():
    snap=release()
    def path():
        return fare_path(snap,'sales','tour')
    assert 'Conditional' in path()
    price=snap['catalog']['prices'][0]
    price.update(kind='reference')
    assert 'Reference' in path()
    for k,v in [('audience','internal'),('status','retired'),('product_id','other'),('id','unlinked')]:
        saved=price[k]
        price[k]=v
        assert 'No linked' in path()
        price[k]=saved
    snap['config']['tools']=[]
    assert path() is None


def test_compaction_keeps_function_properties_and_validation():
    calendar=schemas(['calculate_dates'])[0]['function']['parameters']
    assert 'title' not in calendar
    assert calendar['additionalProperties'] is False
    assert calendar['required']==['start']
    assert 'transit_hours' in calendar['properties']
