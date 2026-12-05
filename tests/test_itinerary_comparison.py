from scripts.tibet_diagnostic import diagnostic_catalog
from beta.catalog_service import CatalogService


def linked_catalog(*, hidden=False, ambiguous=False, linked=True):
    from beta.catalog import Catalog,Entity,CatalogFact
    evidence=[{'source_id':'reviewed-aliases','source_kind':'business_document'}]
    def entity(id,kind,**kwargs):
        return Entity(id=id,kind=kind,names={'en':id},evidence=evidence,source_version='1',status='approved',**kwargs)
    location=entity('lake','experience',aliases=['Lake A','湖甲'])
    if hidden:location.status='imported'
    other=entity('other-lake','experience',aliases=['Lake A','湖甲'])
    links=['lake']+(['other-lake'] if ambiguous else []) if linked else []
    entities=[location,other]
    for id,label in [('a','Lake A'),('b','湖甲')]:
        entities.append(entity(id,'route',module_ids=[id+'-day'],experience_ids=links))
        entities.append(entity(id+'-day','module',facts=[CatalogFact(id=id+'-fact',key='activity_labels',
            value=[label],evidence=evidence,audience='customer',status='approved')]))
    return Catalog(entities=entities)


def test_comparison_uses_only_unique_reviewed_linked_aliases():
    comparison=CatalogService(linked_catalog()).compare(['a','b'],['itinerary'])['itinerary_comparison']
    assert len(comparison['shared'])==1 and not comparison['differences']
    shared=comparison['shared'][0]
    assert shared['experience_id']=='lake'
    assert shared['occurrences']['a'][0]['source_label']=='Lake A'
    assert shared['occurrences']['b'][0]['source_label']=='湖甲'
    assert shared['occurrences']['a'][0]['identity_evidence'][0]['source_id']=='reviewed-aliases'


def test_unreviewed_unlinked_or_ambiguous_aliases_never_prove_equivalence():
    for options in ({'hidden':True},{'ambiguous':True},{'linked':False}):
        comparison=CatalogService(linked_catalog(**options)).compare(['a','b'],['itinerary'])['itinerary_comparison']
        assert comparison['shared']==[]
        assert all(item['state']=='not_documented_for_all_options' for item in comparison['differences'])
        assert all(item['unknown_options'] for item in comparison['differences'])


def test_dimension_summary_separates_difference_unknown_and_conflict():
    from beta.catalog import CatalogFact
    graph=linked_catalog()
    evidence=[{'source_id':'facts','source_kind':'business_document'}]
    a,b=[next(e for e in graph.entities if e.id==id) for id in ('a','b')]
    def fact(id,value):
        return CatalogFact(id=id,key='meal',value=value,evidence=evidence,audience='customer',status='approved')
    a.facts=[fact('a-breakfast','breakfast')];b.facts=[fact('b-breakfast','breakfast')]
    def result():return CatalogService(graph).compare(['a','b'],['meal'])['dimension_comparison'][0]
    assert result()['state']=='shared_recorded_value'
    b.facts[0].value='lunch'
    assert result()['state']=='different_recorded_values'
    b.facts=[]
    assert result()['state']=='incomplete' and result()['unknown_options']==['b']
    b.facts=[fact('b-yes',True),fact('b-one',1)]
    assert result()['state']=='conflicting_records' and result()['conflicting_options']==['b']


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
