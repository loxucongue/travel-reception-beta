import json
from pathlib import Path
import pytest
from scripts.lifecycle_catalog import lifecycle_catalog
from scripts.lifecycle_bundle_review import apply_bundle_review
from beta.catalog_service import CatalogService

ROOT=Path(__file__).resolve().parents[1]
REF='beijing_family_6d_reference'


@pytest.fixture(scope='module')
def reviewed():
    graph,manifest=lifecycle_catalog()
    return graph,manifest,CatalogService(graph)


def test_standard_and_six_day_reference_are_separate_with_originals_retained(reviewed):
    graph,manifest,service=reviewed
    standard=service.read(['beijing_micro_5d'])['items'][0]
    assert not any(f['key']=='family' for f in standard['facts'])
    link=next(f for f in standard['facts'] if f['key']=='alternative_plan')
    assert link['value']['entity_id']==REF
    reference=service.read([REF])['items'][0]
    assert reference['kind']=='module' and reference['duration_days']['value']==6
    assert reference['offer_ids']==[] and reference['material_ids']==[]
    assert reference['independent_sale']==reference['combination']=='unknown'
    source=next(e for e in graph.entities if e.id=='beijing_micro_5d')
    old=[f for f in source.facts if f.key=='family']
    assert len(old)==8 and all(f.status=='retired' for f in old)
    assert len(manifest['bundle_review']['decisions'][0]['originals'])==8
    assert len([e for e in graph.entities if e.kind=='route' and e.status=='approved'])==9


def test_six_day_evidence_exposes_actual_day_six_not_a_five_day_offer(reviewed):
    graph,_,service=reviewed
    itinerary=service.itinerary(REF)
    assert len(itinerary['days'])==6
    assert itinerary['days'][-1]['source_text'][0]['value']=='Day6\n北京送機'
    assert all(d['coverage']['transport']=='unknown' for d in itinerary['days'])
    assert itinerary['days'][-1]['overnight']['state']=='unknown'
    quote=service.quote(REF,departure=None,party_size=3,children=1,group_type='custom')
    assert not quote.get('offers') and not quote.get('references')
    assert not quote.get('conditional_offers') and not quote.get('conditional_references')
    public=json.dumps(service.read([REF]),ensure_ascii=False)
    assert '升等酒店、價格都不對客人講' not in public
    assert '親子行程不報價、不提酒店升等' not in public
    assert all(p.product_id!=REF for p in graph.prices)


def test_reference_bundle_can_be_discovered_read_compared_and_presented_without_retail_rights(reviewed):
    graph,_,service=reviewed
    before=graph.model_dump_json()
    matches=service.search('Beijing family six days',['module'],[],{}, {},12)['matches']
    root=next(m for m in matches if m['entity']['id']==REF)
    assert 'itinerary' in root['available_dimensions']
    read=service.read([REF],['itinerary'])['items'][0]
    assert 'itinerary' in read['available_dimensions'] and not read['unknown_dimensions']
    assert len(read['itinerary']['days'])==6
    compared=service.compare(['beijing_micro_5d',REF],['duration_days','itinerary','independent_sale'])
    assert compared['options'][1]['dimensions']['itinerary']==read['itinerary']
    assert compared['dimension_comparison'][0]['state']=='different_recorded_values'
    assert compared['dimension_comparison'][1]['state']=='incomplete'
    assert all(row['state']=='not_documented_for_all_options' for row in compared['itinerary_comparison']['differences'])
    card=service.present([REF],{},'itinerary',['itinerary'])['cards'][0]
    assert card['details']['itinerary']==read['itinerary'] and not card['material_ids']
    leaf=service.read([REF+'-day-1'],['itinerary'])['items'][0]
    assert 'itinerary' in leaf['unknown_dimensions'] and 'itinerary' not in leaf
    assert graph.model_dump_json()==before


@pytest.mark.parametrize('bad',['source','scope','price','association','sale','target'])
def test_invalid_bundle_is_rejected_atomically(monkeypatch,bad):
    import scripts.lifecycle_bundle_review as module
    monkeypatch.setattr(module,'apply_bundle_review',lambda g,r:(g,[]))
    graph,_=lifecycle_catalog();before=graph.model_dump_json()
    review=json.loads((ROOT/'docs/flash-hardening-20261205/bundle-review.json').read_text(encoding='utf8'))
    row=review['bundles'][0]
    if bad=='source':row['sources'][0]['sha256']='0'*64
    if bad=='scope':row['entities'][0]['facts'][0]['scope']['product_ids']=['beijing_micro_5d']
    if bad=='price':row['entities'][0]['offer_ids']=['standard-price']
    if bad=='association':row['entities'][0]['module_ids']=['unreviewed-module']
    if bad=='sale':row['entities'][0]['independent_sale']='allowed'
    if bad=='target':row['source_link']['value']['entity_id']='missing'
    with pytest.raises(ValueError):apply_bundle_review(graph,review)
    assert graph.model_dump_json()==before
