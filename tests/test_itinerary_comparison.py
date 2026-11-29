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
    assert days[8]['day']==9 and days[8]['state']=='documented'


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
