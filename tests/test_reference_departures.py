from copy import deepcopy
import pytest
from beta.catalog import Catalog, CatalogFact, Entity
from beta.catalog_actions import read_call
from beta.operating_dates import reference_departures


def fact(**kw):
    return {'id':'calendar','key':'departure_schedule','audience':'customer','status':'approved',
            'value':{'start':'2027-03-20','end':'2027-04-10','weekdays':[4,5,6,0],**kw},
            'evidence':[{'source_id':'supplier-sheet','source_kind':'business_document'}]}


def test_partial_week_is_computed_not_a_new_departure_promise():
    r=reference_departures([fact()],{'start':'2027-04-07','end':'2027-04-10'},9)
    dates=r['records'][0]['matching_reference_dates']
    assert [d['date'] for d in dates]==['2027-04-09','2027-04-10']
    assert [d['weekday'] for d in dates]==[4,5]
    assert [d['weekday_name'] for d in dates]==['Friday','Saturday']
    assert r['weekday_numbering']=='Monday=0 through Sunday=6'
    assert r['records'][0]['source_weekday_names']==['Friday','Saturday','Sunday','Monday']
    assert dates[-1]['local_itinerary_last_day']=='2027-04-18'
    assert not r['inventory_confirmed'] and not r['departure_confirmed']


def test_unknown_weekdays_and_outside_window_are_different():
    window={'start':'2027-04-11','end':'2027-04-28'}
    r=reference_departures([fact()],window)
    assert r['status']=='success' and r['records'][0]['matching_reference_dates']==[]
    r=reference_departures([fact(weekdays=None)],window)
    assert r['status']=='insufficient_data' and not r['records'][0]['calculation_complete']
    assert reference_departures([],window)['status']=='insufficient_data'


@pytest.mark.parametrize('number,name',enumerate(['Monday','Tuesday','Wednesday','Thursday','Friday','Saturday','Sunday']))
def test_calendar_weekday_names_are_unambiguous_across_locales(number,name):
    result=reference_departures([fact(start='2027-03-22',end='2027-03-28',weekdays=[number])],
        {'start':'2027-03-22','end':'2027-03-28'})
    row=result['records'][0]
    assert row['source_weekday_names']==[name]
    assert len(row['matching_reference_dates'])==1
    assert row['matching_reference_dates'][0]['weekday_name']==name
    assert row['matching_reference_dates'][0]['weekday']==number


@pytest.mark.parametrize('duration,last_day',[(9,'2027-04-18'),(19,'2027-04-28'),(20,'2027-04-29')])
def test_departure_query_does_not_turn_last_possible_departure_into_holiday_end(duration,last_day):
    result=reference_departures([fact()],{'start':'2027-04-10','end':'2027-04-28'},duration)
    day=result['records'][0]['matching_reference_dates'][0]
    assert day['date']=='2027-04-10'
    assert day['local_itinerary_last_day']==last_day
    assert result['query_purpose']=='departure_search'
    assert 'days_from_local_end_to_window_end' not in day
    assert 'local_itinerary_within_query_window' not in day
    assert 'transport' in result['not_checked'] and 'personal_leave' in result['not_checked']
    unknown=reference_departures([fact()],{'start':'2027-04-10','end':'2027-04-28'})
    assert 'local_itinerary_within_query_window' not in unknown['records'][0]['matching_reference_dates'][0]


@pytest.mark.parametrize('kw',[{'weekdays':[]},{'weekdays':[True]},{'weekdays':[7]},
                              {'weekdays':[1,1]},{'end':'2027-02-30'},{'end':'2027-01-01'}])
def test_invalid_structured_source_stops_import(kw):
    with pytest.raises(ValueError):CatalogFact(**fact(**kw))


def test_multiple_records_remain_separate_and_finite_window():
    r=reference_departures([fact(),{**fact(weekdays=[2]),'id':'other'}],
                          {'start':'2027-04-07','end':'2027-04-10'})
    assert r['status']=='conflict' and len(r['records'])==2
    assert r['records'][1]['matching_reference_dates'][0]['date']=='2027-04-07'
    with pytest.raises(ValueError):reference_departures([fact()],{'start':'2027-01-01','end':'2029-01-01'})


def test_read_preserves_scope_visibility_and_does_not_change_trip():
    private={**fact(),'id':'private','audience':'internal'}
    a=Entity(id='a',kind='route',names={'en':'A'},status='approved',source_version='1',
             evidence=[{'source_id':'s','source_kind':'business_document'}],facts=[CatalogFact(**fact()),CatalogFact(**private)])
    b=a.model_copy(deep=True,update={'id':'b','facts':[]})
    snapshot={'config':{'tools':['read_catalog']},'catalog':Catalog(entities=[a,b]).model_dump(mode='json')}
    before=deepcopy(snapshot)
    r=read_call(snapshot,'read_catalog',{'ids':['a','b'],'departure_window':{'start':'2027-04-10','end':'2027-04-28'}})
    assert len(r['items'][0]['reference_departures']['records'])==1
    assert r['items'][1]['reference_departures']['status']=='insufficient_data'
    assert snapshot==before
    with pytest.raises(ValueError):read_call(snapshot,'read_catalog',{'ids':['a'],
        'departure':'2027-04-10','departure_window':{'start':'2027-04-10','end':'2027-04-28'}})


def test_window_reference_preserves_dates_and_rejects_inaccessible_sources():
    e=[{'source_id':'sheet','source_kind':'business_document'}]
    window={'id':'vacation','label':'Example school vacation','start':'2027-04-10','end':'2027-04-28'}
    calendar=Entity(id='calendar',kind='knowledge',names={'en':'Calendar'},status='approved',source_version='1',evidence=e,
        facts=[CatalogFact(id='windows',key='calendar_windows',value=[window],audience='customer',status='approved',evidence=e),
               CatalogFact(id='secret',key='calendar_windows',value=[window],audience='internal',status='approved',evidence=e)])
    route=Entity(id='a',kind='route',names={'en':'A'},status='approved',source_version='1',evidence=e,facts=[CatalogFact(**fact())])
    snapshot={'config':{'tools':['read_catalog']},'catalog':Catalog(entities=[calendar,route]).model_dump(mode='json')}
    before=deepcopy(snapshot)
    args={'ids':['a'],'departure_window_ref':{'entity_id':'calendar','fact_id':'windows','window_id':'vacation'}}
    r=read_call(snapshot,'read_catalog',args)['items'][0]['reference_departures']
    assert r['query_window']=={'start':'2027-04-10','end':'2027-04-28'}
    assert [d['date'] for d in r['records'][0]['matching_reference_dates']]==['2027-04-10']
    assert r['window_source']['evidence'][0]['source_id']=='sheet'
    assert snapshot==before
    for field,value in [('fact_id','secret'),('window_id','missing'),('entity_id','missing')]:
        bad=deepcopy(args);bad['departure_window_ref'][field]=value
        r=read_call(snapshot,'read_catalog',bad)
        assert r['status']=='insufficient_data' and r['items']==[]
    denied=deepcopy(snapshot)
    denied['rules']=[{'id':'blocked-calendar','kind':'permission','key':'tool:read_catalog','value':False,
                     'scope':{'product_ids':['calendar']},'evidence':e,'status':'approved','audience':'customer'}]
    assert read_call(denied,'read_catalog',args)['reason']=='tool_permission_denied'


def test_invalid_calendar_windows_fail_import():
    base={'id':'w','key':'calendar_windows','evidence':[{'source_id':'s','source_kind':'business_document'}]}
    for windows in [[],[{'id':'x','label':'A','start':'2027-01-01','end':'2026-01-01'}],
                    [{'id':'x','label':'A','start':'2027-01-01','end':'2027-01-02'}]*2]:
        with pytest.raises(ValueError):CatalogFact(**base,value=windows)
