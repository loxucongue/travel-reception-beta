from scripts.tibet_diagnostic import diagnostic_catalog
from beta.catalog_service import CatalogService


def test_shared_stops_and_actual_days_are_not_reported_as_unique_additions():
    service=CatalogService(diagnostic_catalog())
    result=service.compare(['peach_9d_2027','peach_11d_2027'],['itinerary'])['itinerary_comparison']
    shared={item['label']:item['occurrences'] for item in result['shared']}
    assert shared['卡若拉冰川']['peach_9d_2027'][0]['day']==7
    assert shared['卡若拉冰川']['peach_11d_2027'][0]['day']==7
    assert shared['扎什伦布寺']['peach_9d_2027'][0]['day']==8
    assert shared['扎什伦布寺']['peach_11d_2027'][0]['day']==10
    distinct={item['label']:item['occurrences'] for item in result['differences']}
    assert distinct['珠峰大本营']['peach_11d_2027'][0]['day']==8
    assert distinct['珠峰大本营']['peach_9d_2027']==[]
    assert all(day['overnight']['state']=='unknown' for day in result['schedules']['peach_11d_2027']['days'])


def test_unreviewed_day_keeps_position_without_leaking_activity():
    graph=diagnostic_catalog();route=next(e for e in graph.entities if e.id=='peach_11d_2027')
    next(e for e in graph.entities if e.id==route.module_ids[7]).status='imported'
    days=CatalogService(graph).read([route.id])['items'][0]['itinerary']['days']
    assert days[7]['day']==8 and days[7]['state']=='unknown' and not days[7]['activities']
    assert days[8]['day']==9 and days[8]['state']=='partial'


def test_compare_itinerary_dimension_agrees_with_read_and_comparison_schedule():
    service=CatalogService(diagnostic_catalog())
    ids=['peach_9d_2027','peach_11d_2027']
    result=service.compare(ids,['itinerary','missing_dimension'])
    for option in result['options']:
        assert 'itinerary' in option['available_dimensions']
        expected=service.read([option['id']],['itinerary'])['items'][0]['itinerary']
        assert option['dimensions']['itinerary']==expected
        assert result['itinerary_comparison']['schedules'][option['id']]==expected
        assert option['dimensions']['missing_dimension']['state']=='unknown'
    focused=service.compare(ids,['duration_days'])
    assert all('itinerary' not in option['dimensions'] for option in focused['options'])
    assert all('itinerary' in option['available_dimensions'] for option in focused['options'])
    assert focused['itinerary_comparison'] is None


def test_comparison_keeps_unreviewed_module_unknown_in_every_view():
    graph=diagnostic_catalog()
    route=next(e for e in graph.entities if e.id=='peach_11d_2027')
    next(e for e in graph.entities if e.id==route.module_ids[7]).status='imported'
    result=CatalogService(graph).compare(['peach_9d_2027',route.id],['itinerary'])
    day=result['options'][1]['dimensions']['itinerary']['days'][7]
    assert day['state']=='unknown' and day['activities']==[]
    assert result['itinerary_comparison']['schedules'][route.id]['days'][7]==day


def test_itinerary_coverage_separates_activities_from_missing_logistics():
    service=CatalogService(diagnostic_catalog())
    schedule=service.read(['peach_11d_2027'],['itinerary'])['items'][0]['itinerary']
    assert schedule['state']=='partial'
    assert schedule['coverage']['scheduled_days']==11
    assert schedule['coverage']['documented_days_by_dimension']['activities']==11
    assert schedule['coverage']['documented_days_by_dimension']['overnight']==0
    assert schedule['coverage']['documented_days_by_dimension']['transport']==0
    assert all(day['coverage']['activities']=='documented' for day in schedule['days'])
    assert all(day['state']=='partial' for day in schedule['days'])
    card=service.present(['peach_11d_2027'],{},'itinerary',['itinerary'])['cards'][0]
    assert card['details']['itinerary']==schedule


def test_empty_or_hidden_day_is_not_a_documented_itinerary():
    from beta.catalog import Catalog, Entity
    evidence=[{'source_id':'fixture','source_kind':'business_document'}]
    route=Entity(id='r',kind='route',names={'en':'Route'},status='approved',
        evidence=evidence,source_version='1',module_ids=['d'])
    day=Entity(id='d',kind='module',names={'en':'Day'},status='approved',
        evidence=evidence,source_version='1')
    service=CatalogService(Catalog(entities=[route,day]))
    schedule=service.itinerary('r')
    assert schedule['state']=='unknown'
    assert schedule['days'][0]['state']=='unknown'
    assert schedule['coverage']['scheduled_days']==1
    assert not any(schedule['coverage']['documented_days_by_dimension'].values())
    route.module_ids=[]
    assert CatalogService(Catalog(entities=[route,day])).itinerary('r')['state']=='unknown'


def test_unsplit_daily_source_is_preserved_without_claiming_structured_logistics():
    from scripts.tibet_acceptance import rehearsal_catalog
    graph,_=rehearsal_catalog()
    service=CatalogService(graph)
    route='tibet_ali_15d'
    original=service.entities[route]['module_ids'][0]
    raw=[f for f in service.entities[original]['facts'] if f['key']=='raw_day_text']
    assert raw
    schedule=service.read([route],['itinerary'])['items'][0]['itinerary']
    day=schedule['days'][0]
    assert day['source_text']==raw
    assert day['coverage']['source_text']=='documented'
    assert day['coverage']['activities']=='unknown'
    assert day['coverage']['overnight']=='unknown'
    assert day['coverage']['transport']=='unknown'
    assert day['state']=='partial'
    service.entities[original]['facts']=[]
    hidden=service.itinerary(route)['days'][0]
    assert hidden['source_text']==[] and hidden['state']=='unknown'
