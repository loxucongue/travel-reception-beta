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


def test_dimension_summary_separates_difference_unknown_and_multiple_records():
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
    assert result()['state']=='multiple_records_require_interpretation' and result()['multiple_record_options']==['b']
    b.facts=[fact('b-breakfast','breakfast'),fact('b-lunch','lunch')]
    assert result()['state']=='multiple_records_require_interpretation'
    records=CatalogService(graph).compare(['a','b'],['meal'])['options'][1]['dimensions']['meal']['items']
    assert [r['value'] for r in records]==['breakfast','lunch']


def test_nonroute_option_does_not_acquire_a_route_schedule():
    result=CatalogService(linked_catalog()).compare(['a','lake'],['itinerary'])
    assert result['options'][1]['dimensions']['itinerary']['state']=='unknown'
    assert result['itinerary_comparison']['shared']==[]
    assert all(item['unknown_options']==['lake'] for item in result['itinerary_comparison']['differences'])


def test_itinerary_projection_retains_scopes_sources_and_meaningful_unknowns():
    from datetime import date
    from beta.catalog import Scope
    from beta.domain import Claim
    graph=linked_catalog()
    module=next(e for e in graph.entities if e.id=='a-day')
    fact=module.facts[0]
    fact.scope=Scope(product_ids=['a-day'],service_modes=['sales'])
    fact.valid_from=date(2026,1,1);fact.valid_until=date(2027,12,31)
    module.overnight=Claim(state='unknown',evidence=fact.evidence,updated_event_revision=7)
    before=graph.model_dump(mode='json')
    result=CatalogService(graph,today=date(2026,12,5),mode='sales').itinerary('a')['days'][0]
    projected=result['activity_labels'][0]
    assert projected['id']==fact.id and projected['value']==fact.value
    assert projected['scope']['product_ids']==['a-day'] and projected['scope']['service_modes']==['sales']
    assert projected['valid_from']=='2026-01-01' and projected['valid_until']=='2027-12-31'
    assert projected['evidence'][0]['source_id']=='reviewed-aliases'
    assert result['overnight']['updated_event_revision']==7 and result['overnight']['evidence']
    assert result['transport']=={'state':'unknown'}
    assert graph.model_dump(mode='json')==before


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
    assert all(day['overnight']['state']=='unknown' for day in service.itinerary('peach_11d_2027')['days'])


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
        assert 'schedules' not in result['itinerary_comparison']
        assert result['itinerary_comparison']['schedule_location']=='options[].dimensions.itinerary'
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
    assert 'schedules' not in result['itinerary_comparison']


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
    assert [(f['id'],f['value'],f['evidence']) for f in day['source_text']]==[(f['id'],f['value'],f['evidence']) for f in raw]
    assert [f for f in service.entities[original]['facts'] if f['key']=='raw_day_text']==raw
    assert day['coverage']['source_text']=='documented'
    assert day['coverage']['activities']=='unknown'
    assert day['coverage']['overnight']=='unknown'
    assert day['coverage']['transport']=='unknown'
    assert day['state']=='partial'
    service.entities[original]['facts']=[]
    hidden=service.itinerary(route)['days'][0]
    assert hidden['source_text']==[] and hidden['state']=='unknown'
