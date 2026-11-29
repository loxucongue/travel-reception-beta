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
