"""Final candidate evidence, not a required customer wording test."""
from datetime import date
import pytest
from beta.catalog_service import CatalogService
from scripts.lifecycle_catalog import lifecycle_catalog


@pytest.fixture(scope='module')
def reviewed():
    return lifecycle_catalog()


@pytest.mark.parametrize('product',['peach_11d_2027','peach_9d_2027'])
def test_photography_terms_are_available_to_focused_reads_and_quote(reviewed,product):
    graph,manifest=reviewed
    service=CatalogService(graph,today=date(2026,12,5))
    item=service.read([product],['included','excluded'])['items'][0]
    facts={f['id']:f for f in item['facts']}
    assert facts[product+'.photography-video-included']['key']=='included'
    assert facts[product+'.photography-portrait-excluded']['key']=='excluded'
    for id in [product+'.photography-video-included',product+'.photography-portrait-excluded']:
        fact=facts[id]
        original=next(f for e in graph.entities if e.id==product for f in e.facts if f.id==id)
        assert fact['evidence'] and all(e['source_id'] and e['sha256'] for e in fact['evidence'])
        assert all(e.quote==original.value for e in original.evidence)
    quote=service.quote(product,'2027-03-20',2,0,'shared')
    assert any(f['id']==product+'.photography-video-included' for f in quote['fare_coverage']['included']['facts'])
    assert any(f['id']==product+'.photography-portrait-excluded' for f in quote['fare_coverage']['excluded']['facts'])
    old=next(f for e in graph.entities if e.id==product for f in e.facts if f.id==product+'.followup_20261019_tea-0')
    assert old.status=='retired'
    assert all(f['id']!=old.id for f in service.read([product])['items'][0]['facts'])
    decision=next(d for d in manifest['content_review']['decisions'] if any(f['id']==old.id for f in d['originals']))
    assert not decision['business_approved'] and decision['originals'][0]['value']==old.value


def test_photography_normalization_preserves_other_routes_and_introduction_references(reviewed):
    graph,_=reviewed
    service=CatalogService(graph,today=date(2026,12,5))
    for product in ['beijing_micro_5d','yunnan_tw_8d']:
        assert not any('.photography-video-included' in f['id'] for f in service.read([product])['items'][0]['facts'])
    facts={e.id:{f.id:f for f in e.facts} for e in graph.entities}
    for intro in graph.introductions:
        if intro.status=='approved':
            for item in intro.items:
                if item.kind=='fact':assert facts[intro.product_id][item.reference_id].status=='approved'


@pytest.mark.parametrize('product',['tibet_ali_15d','yunnan_tw_8d'])
def test_other_reviewed_inclusions_and_exclusions_reach_the_same_tools(reviewed,product):
    graph,manifest=reviewed
    service=CatalogService(graph,today=date(2026,12,5))
    focused=service.read([product],['included','excluded'])['items'][0]
    assert all(any(f['key']==key for f in focused['facts']) for key in ('included','excluded'))
    quote=service.quote(product,'',2,0,'shared')
    for key in ('included','excluded'):
        assert quote['fare_coverage'][key]['facts']==[f for f in focused['facts'] if f['key']==key]
    decisions=[d for d in manifest['content_review']['decisions'] if d['product']==product and '2026-12-05:' in d['reason']]
    for d in decisions:
        original=d['originals'][0]['value']
        # Exact spans preserve qualifications and units; no new product promise.
        assert ''.join(f['value'] for f in d['new_facts'])==original
    if product=='yunnan_tw_8d':
        tips=service.read([product],['tips'])['items'][0]['facts']
        assert any(f['id']=='yunnan_tw_8d.inclusions-5:tips' for f in tips)
