from datetime import date

import pytest

from beta.catalog_actions import read_call, DateDifference
from test_quote_window import service


SNAPSHOT={'config':{'tools':['calculate_dates']},'rules':[], 'catalog':{'entities':[]}}


@pytest.mark.parametrize('start,n,end',[('2027-01-07',5,'2027-01-11'),
    ('2028-02-28',2,'2028-02-29'),('2027-12-31',2,'2028-01-01'),('2027-03-05',1,'2027-03-05')])
def test_local_span_starts_at_day_one_and_never_verifies_transport(start,n,end):
    result=read_call(SNAPSHOT,'calculate_dates',dict(start=start,local_days=n))
    assert result['operation']=='local_itinerary'
    assert result['end']==end and result['inclusive_calendar_days']==n
    assert 'transport_schedules' in result['not_checked']
    assert result['endpoint_time_coverage']['end']=='unknown'


@pytest.mark.parametrize('bad',[dict(local_days=True),dict(local_days=0),dict(local_days=-1),
    dict(local_days=3,offset_days=2),dict(local_days=3,end='2027-02-03'),dict(local_days=10**12)])
def test_local_days_rejects_ambiguous_or_invalid_operations(bad):
    with pytest.raises(ValueError):
        read_call(SNAPSHOT,'calculate_dates',dict(start='2027-02-01',**bad))


@pytest.mark.parametrize('start,end,expected',[
    ('2026-12-27','2027-01-01',4),
    ('2027-01-01','2027-01-01',0),
    ('2027-01-01','2027-01-02',0),
    ('2028-02-28','2028-03-01',1),
    ('2027-01-02','2027-01-01',None),
])
def test_interior_dates_do_not_confirm_usable_travel_time(start,end,expected):
    result=read_call(SNAPSHOT,'calculate_dates',{'start':start,'end':end})
    assert result['interior_calendar_days']==expected
    assert result['endpoint_time_coverage']['start']=='unknown'
    assert result['endpoint_time_coverage']['end']=='unknown'


def test_calendar_endpoint_weekdays_do_not_compute_personal_leave_or_holidays():
    result=read_call(SNAPSHOT,'calculate_dates',{'start':'2027-04-03','end':'2027-04-11'})
    assert result['inclusive_calendar_days']==9
    assert result['endpoint_weekdays']=={'convention':'Monday=0 through Sunday=6','start':5,'end':6}
    assert {'public_holiday_calendar','customer_work_calendar','transport_schedules'} <= set(result['not_checked'])
    assert 'leave_days' not in result and 'working_days' not in result


@pytest.mark.parametrize('start,offset,expected',[
    ('2027-03-26',-30,'2027-02-24'),
    ('2028-03-26',-30,'2028-02-25'),
    ('2027-01-10',-30,'2026-12-11'),
    ('2028-02-28',1,'2028-02-29'),
    ('2027-02-28',1,'2027-03-01'),
    ('2027-03-26',0,'2027-03-26'),
])
def test_calendar_shift_including_leap_year_and_previous_year(start,offset,expected):
    result=read_call(SNAPSHOT,'calculate_dates',{'start':start,'offset_days':offset})
    assert result['end']==expected and result['days']==offset
    assert result['operation']=='shift'


@pytest.mark.parametrize('args',[
    {'start':'2027-03-01'},
    {'start':'2027-03-01','end':'2027-03-02','offset_days':1},
    {'start':'2027-03-01','offset_days':True},
    {'start':'2027-03-01','offset_days':1.5},
    {'start':'2027-03','offset_days':1},
])
def test_date_arithmetic_requires_one_unambiguous_operation(args):
    with pytest.raises(ValueError):DateDifference.model_validate(args)


def test_calendar_overflow_is_a_parameter_error():
    with pytest.raises(ValueError,match='calendar range'):
        read_call(SNAPSHOT,'calculate_dates',{'start':'0001-01-01','offset_days':-1})


def test_quote_returns_sourced_notice_cutoffs_not_booking_confirmation():
    result=service().quote('r','',2,0,'shared',
        departure_window={'start':'2027-09-01','end':'2027-09-30'})
    notice=result['offers'][0]['notice_calculation']
    assert notice['as_of']=='2027-01-01' and notice['minimum_notice_days']==30
    assert notice['cutoff_by_departure']=={
        '2027-09-07':'2027-08-08','2027-09-14':'2027-08-15','2027-09-21':'2027-08-22'}
    assert notice['evidence'][0]['source_id']=='price-sheet'
    assert result['availability']['state']=='unknown' and not result['booking']


def test_quote_notice_boundary_is_inclusive_and_explains_inapplicability():
    ok=service(date(2027,8,8)).quote('r','2027-09-07',2,0,'shared')
    assert len(ok['offers'])==1
    late=service(date(2027,8,9)).quote('r','2027-09-07',2,0,'shared')
    assert not late['offers']
    assert late['inapplicable'][0]['reasons']==['minimum_notice_days']
    assert late['inapplicable'][0]['notice_calculation']['cutoff_by_departure']=={'2027-09-07':'2027-08-08'}


def test_no_date_never_invents_customer_date_or_notice_cutoff():
    result=service().quote('r','',2,0,'shared')
    assert all(o['notice_calculation']['cutoff_by_departure']=={} for o in result['offers'])
    graph=service().catalog
    for price in graph.prices:price.eligibility=None
    from beta.catalog_service import CatalogService
    result=CatalogService(graph,today=date(2027,1,1)).quote('r','2027-09-07',2,0,'shared')
    assert result['offers'][0]['notice_calculation'] is None
