import json
from pathlib import Path

import pytest

from beta.catalog_service import CatalogService
from scripts.build_experience_candidates import build


ROOT = Path(__file__).resolve().parents[1]


def inputs():
    graph = json.loads((ROOT / 'seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    selections = json.loads((ROOT / 'seed/tibet-v2/experience-selections.json').read_text(encoding='utf8'))['selections']
    return graph, selections


def test_candidates_are_sourced_pending_and_linked_without_mutating_original():
    graph, selections = inputs()
    original = json.dumps(graph, sort_keys=True)
    result = build(graph, selections, ROOT / 'seed/legacy')
    assert json.dumps(graph, sort_keys=True) == original
    experiences = [e for e in result.entities if e.kind == 'experience']
    assert len(experiences) == 4
    for e in experiences:
        assert e.status == 'imported'
        assert e.independent_sale == e.combination == 'unknown'
        assert e.duration_days.state == 'unknown'
        assert not e.offer_ids and not e.material_ids
        assert all(f.status == 'imported' and f.scope.product_ids == [e.id] for f in e.facts)
    assert not any(e['kind'] == 'experience' for e in CatalogService(result).entities.values())
    # Isolated approval fixture verifies generic discovery/read linkage, not business approval.
    for e in result.entities:
        e.status = 'approved'
        for f in e.facts:
            f.status = 'approved'
    service = CatalogService(result)
    found = service.search('lakes', ['experience'], [], {}, {})
    assert found['matches'][0]['entity']['id'] == 'experience-ali15-lakes'
    chinese = service.search('三大圣湖', ['experience'], [], {}, {})
    assert chinese['matches'][0]['entity']['id'] == 'experience-ali15-lakes'
    detail = service.read(['experience-ali15-lakes'])['items'][0]
    assert [r['id'] for r in detail['related_routes']] == ['tibet_ali_15d']
    assert len(detail['facts']) == 2  # Includes vehicle-vs-trekking qualification.
    next(e for e in result.entities if e.id == 'tibet_ali_15d').status = 'imported'
    assert CatalogService(result).read(['experience-ali15-lakes'])['items'][0]['related_routes'] == []


@pytest.mark.parametrize('mutation', ['internal', 'conflict', 'source', 'scope'])
def test_reject_unusable_or_changed_evidence(mutation):
    graph, selections = inputs()
    selected = selections[0]
    route = next(e for e in graph['entities'] if e['id'] == selected['route_id'])
    fact = next(f for f in route['facts'] if f['id'] == selected['fact_ids'][0])
    if mutation == 'internal': fact['audience'] = 'internal'
    if mutation == 'conflict': fact['status'] = 'conflict'
    if mutation == 'source': fact['value'] = 'unverified replacement'
    if mutation == 'scope': fact['scope']['product_ids'] = ['another-route']
    with pytest.raises(ValueError):
        build(graph, [selected], ROOT / 'seed/legacy')


def test_engineering_experiences_are_opt_in_and_do_not_approve_source_catalogue():
    from scripts.tibet_acceptance import rehearsal_catalog
    before = (ROOT / 'seed/tibet-v2/catalog.json').read_bytes()
    baseline, _ = rehearsal_catalog()
    trial, manifest = rehearsal_catalog(experience_candidates=True)
    assert not any(e.kind == 'experience' for e in baseline.entities)
    assert len([e for e in trial.entities if e.kind == 'experience' and e.status == 'approved']) == 4
    assert manifest['trial_only'] and not manifest['business_approved']
    assert not manifest['experience_trial']['business_approved']
    assert (ROOT / 'seed/tibet-v2/catalog.json').read_bytes() == before
