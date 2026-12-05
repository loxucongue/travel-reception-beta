import copy,json
from pathlib import Path
from datetime import date
import pytest
from beta.catalog_service import CatalogService
from beta.catalog import TravelPlan,PlanItem
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.lifecycle_itinerary_review import apply_itinerary_review


@pytest.fixture(scope='module')
def reviewed():return lifecycle_catalog()


def test_yunnan_source_days_are_available_without_invented_logistics(reviewed):
    graph,manifest=reviewed;s=CatalogService(graph,today=date(2026,12,5))
    route=next(e for e in graph.entities if e.id=='yunnan_tw_8d')
    days=s.read([route.id],['itinerary'])['items'][0]['itinerary']
    assert len(days['days'])==8 and days['state']=='partial'
    assert all(d['coverage']['activities']=='documented' for d in days['days'])
    assert all(d['overnight']['state']==d['transport']['state']=='unknown' for d in days['days'])
    original=next(f for f in route.facts if f.key=='daily_itinerary')
    for i,id in enumerate(route.module_ids,1):
        module=next(e for e in graph.entities if e.id==id)
        assert module.duration_days.value==1
        assert module.combination==module.independent_sale=='unknown'
        assert module.start_place.state==module.end_place.state=='unknown'
        assert all(e.quote in original.value and e.quote.startswith('D'+str(i)) for e in module.evidence)
        assert all(f.evidence and f.scope.product_ids==[id] for f in module.facts)
    plan=TravelPlan(id='plan',trip_id='trip',source_event_revision=1,items=[PlanItem(module_id=id) for id in route.module_ids])
    checked=s.check_plan(plan,8)
    assert checked['known_days']==8 and checked['holiday_fit']=='fits_duration_only'
    assert checked['status']=='insufficient_data' and not checked['inventory_confirmed']
    assert not manifest['itinerary_review']['decisions'][0]['business_approved']


def test_beijing_fare_coverage_exposes_exact_faq_facts_without_cross_product_transfer(reviewed):
    graph,manifest=reviewed;s=CatalogService(graph,today=date(2026,12,5))
    quote=s.quote('beijing_micro_5d','2027-03-15',2,0,'private')
    assert quote['references'] and not quote['offers']
    for key in ('included','excluded'):
        facts=quote['fare_coverage'][key]['facts']
        assert facts and all(f['scope']['product_ids']==['beijing_micro_5d'] for f in facts)
        originals={f.id:f for e in graph.entities if e.id=='beijing_micro_5d' for f in e.facts}
        assert all(e.quote==f['value'] for f in facts for e in originals[f['id']].evidence)
    assert not any(f['id'].startswith('beijing_micro_5d.') for f in s.read(['yunnan_tw_8d'])['items'][0]['facts'])
    for row in manifest['content_review']['decisions']:
        if row['product']=='beijing_micro_5d' and 'FAQ facts' in row['reason']:
            assert all(f['value'] in row['originals'][0]['value'] for f in row['new_facts'])


def test_all_route_introductions_still_complete_and_unknown_days_stay_unknown(reviewed):
    graph,_=reviewed;s=CatalogService(graph,today=date(2026,12,5),mode='sales')
    routes=[e for e in graph.entities if e.kind=='route']
    assert len(routes)==9
    for route in routes:
        result=s.introduce([route.id])
        assert result['status']=='success' and result['items']
    for id in ('tibet_winter_8d',):
        assert s.itinerary(id)['state']=='unknown' and s.itinerary(id)['days']==[]


def test_partial_schedule_exposes_known_days_without_filling_empty_slots(reviewed):
    graph,_=reviewed;s=CatalogService(graph)
    schedule=s.read(['beijing_micro_5d'],['itinerary'])['items'][0]['itinerary']
    assert len(schedule['days'])==5 and schedule['state']=='partial'
    assert [d['coverage']['activities'] for d in schedule['days']]==['unknown','documented','documented','documented','unknown']
    assert all(d['overnight']['state']==d['transport']['state']=='unknown' for d in schedule['days'])
    assert schedule['days'][0]['activities']==schedule['days'][4]['activities']==[]
    assert all(f['evidence'] for d in schedule['days'][1:4] for f in d['activities'])
    assert len(s.itinerary('beijing_family_6d_reference')['days'])==6


@pytest.mark.parametrize('fault',['changed_source','reordered_days','missing_day','invented_label','existing_modules'])
def test_review_never_silently_replaces_or_infers_source_days(reviewed,fault):
    g=reviewed[0].model_copy(deep=True)
    route=next(e for e in g.entities if e.id=='yunnan_tw_8d')
    g.entities=[e for e in g.entities if e.id not in route.module_ids];route.module_ids=[]
    review=json.loads(Path('docs/flash-hardening-20261205/itinerary-review.json').read_text(encoding='utf8'))
    review['items']=review['items'][:1]
    row=review['items'][0]
    if fault=='changed_source':row['sources'][0]['sha256']='changed'
    elif fault=='reordered_days':row['days'][0],row['days'][1]=row['days'][1],row['days'][0]
    elif fault=='missing_day':row['days'].pop()
    elif fault=='invented_label':row['days'][0]['segments'][0]['labels']=['Invented hotel']
    elif fault=='existing_modules':route.module_ids=['old-module']
    before=g.model_dump()
    with pytest.raises(ValueError):apply_itinerary_review(g,review)
    assert g.model_dump()==before


def test_new_migrations_are_in_the_lifecycle_fingerprint():
    from scripts.run_lifecycle_population import runtime_fingerprint
    files=runtime_fingerprint()['files']
    for stem in ('itinerary','prerequisite'):
        assert 'scripts/lifecycle_'+stem+'_review.py' in files
        assert 'docs/flash-hardening-20261205/'+('price-' if stem=='prerequisite' else '')+stem+'-review.json' in files
