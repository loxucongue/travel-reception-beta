"""Reviewed data and presentation fidelity, not required model response wording."""
import copy
import json
from datetime import date
import pytest
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release,default_configuration
from scripts.lifecycle_catalog import lifecycle_catalog,ROOT
from scripts.lifecycle_claim_review import apply_claim_review


@pytest.fixture(scope='module')
def reviewed():
    graph,manifest=lifecycle_catalog()
    return graph,manifest,CatalogService(graph,today=date(2026,12,5),mode='sales')


@pytest.mark.parametrize('product',['peach_11d_2027','peach_9d_2027','tibet_essence_8d',
    'tibet_linzhi_8d','tibet_overview_10d','tibet_winter_8d','tibet_ali_15d','beijing_micro_5d','yunnan_tw_8d'])
def test_each_product_has_its_own_shopping_terms_without_cross_product_money(reviewed,product):
    graph,manifest,service=reviewed
    facts=service.read([product],['shopping'])['items'][0]['facts']
    assert len(facts)==1
    decision=next(d for d in manifest['claim_review']['decisions'] if d.get('product_id')==product and d['new_fact']['key']=='shopping')
    assert facts[0]['id']==decision['new_fact']['id']
    assert facts[0]['value']==decision['new_fact']['value']
    assert decision['new_fact']['scope']['product_ids']==[product]
    if product.startswith('peach_'):assert '5,000' not in facts[0]['value']
    else:assert '5,000' in facts[0]['value']
    assert not decision['business_approved']


def test_introduction_and_question_answering_use_identical_reviewed_facts(reviewed):
    graph,manifest,service=reviewed
    entities={e.id:e for e in graph.entities}
    introductions={i.id:i for i in graph.introductions}
    changed=0
    for decision in manifest['claim_review']['decisions']:
        if 'new_fact' not in decision:continue
        e=entities[decision['product_id']];facts={f.id:f for f in e.facts}
        for old in decision['originals']:
            current=facts[old['id']].model_dump(mode='json')
            assert current=={**old,'status':'retired'}
        new=decision['new_fact']
        assert facts[new['id']].evidence[-1].source_kind=='operator_review'
        assert facts[new['id']].evidence[-1].quote==new['value']
        for ref in decision['introduction_changes']:
            if 'original_introduction' in ref:
                old=ref['original_introduction'];intro=introductions[old['id']]
                assert intro.version!=old['version']
                assert [(i.id,i.kind) for i in intro.items]==[(i['id'],i['kind']) for i in old['items']]
                assert [i.reference_id for i in intro.items if i.kind=='material']==[i['reference_id'] for i in old['items'] if i['kind']=='material']
            else:
                item=next(i for i in introductions[ref['introduction_id']].items if i.id==ref['item_id'])
                assert item.reference_id==new['id']
                changed+=1
    assert changed>0
    for intro in graph.introductions:
        rendered=service.introduce([intro.product_id])
        assert rendered['status']=='success'
    compile_catalog_release(default_configuration('claim-review'),graph,trial=True)


def test_review_does_not_reintroduce_old_performance_or_reservation_claims_as_public_data(reviewed):
    _,_,service=reviewed
    for product in ['peach_11d_2027','peach_9d_2027']:
        details=service.read([product])['items'][0]
        text=json.dumps(details,ensure_ascii=False)
        assert '85-90%' not in text and '移動氧艙' not in text
        intro=json.dumps(service.introduce([product]),ensure_ascii=False)
        assert '85-90%' not in intro and '移動氧艙' not in intro
    details=json.dumps(service.read(['yunnan_tw_8d']),ensure_ascii=False)
    assert '名額會先幫您留好' not in details and '名額也會先幫您留好' not in details


def test_material_pixels_and_associations_are_preserved(reviewed):
    graph,manifest,_=reviewed
    decision=next(d for d in manifest['claim_review']['decisions'] if 'material_id' in d)
    old=decision['original'];new=decision['updated']
    assert {k:v for k,v in new.items() if k not in ('caption','evidence')}=={k:v for k,v in old.items() if k not in ('caption','evidence')}
    assert new['evidence'][:-1]==old['evidence']


def test_ali_accommodation_exception_is_part_of_the_same_public_claim(reviewed):
    graph,manifest,service=reviewed
    facts=service.read(['tibet_ali_15d'],['accommodation'])['items'][0]['facts']
    assert len(facts)==1
    decision=next(d for d in manifest['claim_review']['decisions']
        if d.get('product_id')=='tibet_ali_15d' and d['new_fact']['key']=='accommodation')
    assert facts[0]['value']==decision['new_fact']['value']
    assert len(decision['originals'])==5
    intro=service.introduce(['tibet_ali_15d'])
    assert any(item.get('value')==facts[0]['value'] for item in intro['items'])
    # No other product inherits this supplier/product exception.
    for product in ('peach_11d_2027','peach_9d_2027'):
        assert facts[0]['id'] not in {f['id'] for f in service.read([product])['items'][0]['facts']}


@pytest.mark.parametrize('change',['hash','duplicate','scope','date','empty'])
def test_invalid_review_is_atomic(monkeypatch,change):
    # Reconstruct the pre-review graph without changing source files.
    import scripts.lifecycle_claim_review as module
    original=module.apply_claim_review
    monkeypatch.setattr(module,'apply_claim_review',lambda g,r:(g,[]))
    graph,_=lifecycle_catalog();before=graph.model_dump_json()
    review=json.loads((ROOT/'docs/flash-hardening-20261205/claim-review.json').read_text(encoding='utf8'))
    row=review['groups'][1]
    if change=='hash':row['sources'][0]['sha256']='0'*64
    elif change=='duplicate':row['sources'].append(copy.deepcopy(row['sources'][0]))
    elif change=='empty':row['value']=''
    else:
        first=review['groups'][0];entity=next(e for e in graph.entities if e.id==first['product_id'])
        facts={f.id:f for f in entity.facts}
        if change=='scope':facts[first['sources'][0]['id']].scope.service_modes=['sales']
        else:
            facts[first['sources'][0]['id']].valid_from=date(2028,1,1)
            facts[first['sources'][1]['id']].valid_until=date(2027,12,31)
        for source in first['sources']:source['sha256']=module.fingerprint(facts[source['id']].model_dump(mode='json'))
        before=graph.model_dump_json()
    with pytest.raises(ValueError):original(graph,review)
    assert graph.model_dump_json()==before


def test_structured_fact_review_keeps_scope_sources_and_introduction_identity(reviewed):
    graph,_,_=reviewed
    review=json.loads((ROOT/'docs/flash-hardening-20261206/structured-lodging-review.json').read_text(encoding='utf8'))
    original=graph.model_dump_json()
    candidate,decisions=apply_claim_review(graph,review)
    assert graph.model_dump_json()==original  # Trial never mutates accepted source.
    assert candidate.prices==graph.prices and candidate.materials==graph.materials
    service=CatalogService(candidate,today=date(2026,12,6),mode='sales')
    for row,decision in zip(review['groups'],decisions):
        facts=service.read([row['product_id']],['hotel'])['items'][0]['facts']
        assert len(facts)==1 and facts[0]['value']==row['value']
        assert facts[0]['scope']['product_ids']==[row['product_id']]
        assert json.loads(decision['new_fact']['evidence'][-1]['quote'])==row['value']
        assert facts[0]['evidence'][-1]['sha256']==decision['new_fact']['evidence'][-1]['sha256']
        assert facts[0]['value']['source_text']==decision['originals'][0]['value']
        assert facts[0]['value']['night_by_night_schedule']['state']=='unknown'
        introduced=service.introduce([row['product_id']])
        assert any(i.get('value')==row['value'] for i in introduced['items'])
    compared=service.compare([r['product_id'] for r in review['groups']],['hotel'])
    assert compared['dimension_comparison'][0]['state']=='different_recorded_values'
    compile_catalog_release(default_configuration('structured-lodging-trial'),candidate,trial=True)


@pytest.mark.parametrize('value',[{},[],42,None])
def test_empty_or_non_content_structure_rejected(reviewed,value):
    graph,_,_=reviewed
    review=json.loads((ROOT/'docs/flash-hardening-20261206/structured-lodging-review.json').read_text(encoding='utf8'))
    review['groups'][0]['value']=value
    with pytest.raises(ValueError,match='content and rationale'):apply_claim_review(graph,review)
