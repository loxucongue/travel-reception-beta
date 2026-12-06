import hashlib
import json

import pytest

from beta.catalog import Catalog
from beta.catalog_service import CatalogService
from scripts.lifecycle_knowledge import public_knowledge


def source(**updates):
    content = json.dumps({'modules': [{
        'key': 'identity', 'title': '公司身份', 'summary': '公司与服务范围',
        'topics': ['公司'], 'instructions': 'legacy mandatory wording',
        'facts': [{'text': '示例公司；地区服务仍需按产品确认。',
                   'answer_requirements': ['legacy exact phrase']}]}]}, ensure_ascii=False)
    return {'source_id': 4, 'revision_id': 7, 'content': content,
            'content_hash': hashlib.sha256(content.encode()).hexdigest(),
            'status': 'active', 'ai_enabled': 1, 'runtime_scope': 'live', **updates}


def test_active_public_facts_are_retrievable_with_frozen_provenance_only():
    entities, decisions = public_knowledge({'published_sources': [source()]})
    service = CatalogService(Catalog(entities=entities))
    result = service.read([entities[0].id])['items'][0]
    assert result['facts'][0]['value'] == '示例公司；地区服务仍需按产品确认。'
    proof = result['facts'][0]['evidence'][0]
    assert proof['source_id'] == 'global-knowledge:4:7'
    assert proof['pointer'] == '/modules/0/facts/0/text'
    assert proof['sha256'] == source()['content_hash']
    assert 'legacy' not in json.dumps(result, ensure_ascii=False).replace('legacy_release', '')
    assert not entities[0].supplier_id and not entities[0].destination_ids
    assert decisions[0]['decision'] == 'active_public_facts_for_isolated_trial'


@pytest.mark.parametrize('change', [dict(status='retired'), dict(ai_enabled=0), dict(runtime_scope='sandbox')])
def test_inactive_sources_are_never_enabled(change):
    entities, decisions = public_knowledge({'published_sources': [source(**change)]})
    assert entities == []
    assert decisions[0]['decision'] == 'inactive_not_loaded'


def test_modified_source_is_rejected_instead_of_silently_trusted():
    with pytest.raises(ValueError, match='hash mismatch'):
        public_knowledge({'published_sources': [source(content_hash='0' * 64)]})


def test_company_business_outcome_is_data_not_legacy_dispatch(tmp_path):
    from scripts.lifecycle_knowledge import company_policy
    from beta.catalog_release import compile_catalog_release, default_configuration
    from beta.catalog_runtime import prompt
    path=tmp_path/'company.py'
    path.write_text("OFFICE_TEXT='Approved office explanation'\nLICENSE_TEXT='Approved license explanation'\nINSTRUCTION='Explain then handoff'\nraise Exception('must never execute source')\n",encoding='utf8')
    entity,rule,decision=company_policy(path)
    snapshot=compile_catalog_release(default_configuration('test'),Catalog(entities=[entity],rules=[rule]),trial=True)
    assert rule.kind=='method'
    assert 'handoff' in prompt(snapshot,'sales')
    assert 'handoff' in prompt(snapshot,'platform')
    item=CatalogService(snapshot['catalog']).read([entity.id])['items'][0]
    assert {f['value'] for f in item['facts']}=={'Approved office explanation','Approved license explanation'}
    assert decision['source_sha256']==hashlib.sha256(path.read_bytes()).hexdigest()


def test_reviewed_reference_method_is_visible_only_for_its_product_candidates():
    from pathlib import Path
    from beta.catalog import Entity
    from beta.catalog_release import compile_catalog_release,default_configuration
    from beta.scoped_rules import resolve_rules
    from scripts.lifecycle_knowledge import reviewed_business_methods
    root=Path(__file__).resolve().parents[1]
    review=json.loads((root/'docs/flash-hardening-20261206/intro-business-review.json').read_text(encoding='utf8'))
    _,rules,_=reviewed_business_methods(root,review)
    ids=['peach_11d_2027','peach_9d_2027','unrelated']
    graph=Catalog(rules=rules,entities=[Entity(id=id,kind='route',names={'en':id},status='approved',
        evidence=rules[0].evidence,source_version='test') for id in ids])
    snapshot=compile_catalog_release(default_configuration('scope-test'),graph,trial=True)
    for mode in ('sales','platform'):
        service=CatalogService(snapshot['catalog'],mode=mode)
        for id in ids:
            item=service.read([id])['items'][0]
            assert bool(item['applicable_rules'])==(id!='unrelated')
            if id!='unrelated':assert item['applicable_rules'][0]['kind']=='method'
        assert resolve_rules(snapshot['rules'],mode=mode)==[]
