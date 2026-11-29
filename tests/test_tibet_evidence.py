import hashlib
import json
from pathlib import Path
from scripts.audit_tibet_evidence import verify, audit
from scripts.build_tibet_candidate import build


def fixture(tmp_path):
    raw=json.dumps({'facts':[{'text':'Hotel breakfast is included.'}]},ensure_ascii=False).encode()
    (tmp_path/'source.json').write_bytes(raw)
    return {'source_id':'source.json','sha256':hashlib.sha256(raw).hexdigest(),'pointer':'/facts/0'}


def test_hash_pointer_and_exact_excerpt_are_all_required(tmp_path):
    evidence=fixture(tmp_path)
    assert verify(evidence,tmp_path,'breakfast is included')['status']=='source_verified'
    assert verify(evidence,tmp_path,'All meals included')['status']=='excerpt_not_found'
    assert verify({**evidence,'pointer':'/facts/1'},tmp_path,'breakfast')['status']=='pointer_unresolved'
    assert verify({**evidence,'sha256':'0'*64},tmp_path,'breakfast')['status']=='hash_mismatch'
    assert verify({**evidence,'source_id':'../outside.json'},tmp_path,'breakfast')['status']=='invalid_source_path'
    (tmp_path/'source.json').write_text('{}',encoding='utf8')
    assert verify(evidence,tmp_path,'breakfast')['status']=='hash_mismatch'


def test_tibet_candidate_every_fact_resolves_but_is_not_approved():
    graph,_=build()
    data=graph.model_dump(mode='json')
    root=Path(__file__).resolve().parents[1]
    report=audit(data,root/'seed/legacy')
    visual=[r for r in report['rows'] if all(e['status']=='visual_review_required' for e in r['evidence'])]
    assert report['facts']>300 and report['verified']+len(visual)==report['facts']
    assert len(visual)==20
    assert all(not r['verified'] for r in visual)
    assert not report['business_approval']
    assert all(e.status=='imported' for e in graph.entities)
    for entity in graph.entities:
        if entity.kind=='route':
            for fact in entity.facts:
                assert all(e.quote==fact.value for e in fact.evidence)


def test_separated_methods_are_preserved_for_review_not_product_facts():
    graph,reviews=build()
    moved=[r for r in reviews if r.get('classification')=='method_candidate']
    assert len(moved)==8
    for item in moved:
        entity=next(e for e in graph.entities if e.id==item['entity_id'])
        assert item['fact_id'] not in {f.id for f in entity.facts}
        assert item['original']['value'] and item['original']['evidence']
        assert item['status']=='pending_review'
