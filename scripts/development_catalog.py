"""Explicit test configuration; does not rewrite imported sources or approve production data."""
import hashlib
import json
from pathlib import Path
from beta.catalog import Catalog, CatalogFact

ROOT = Path(__file__).resolve().parents[1]


def development_catalog():
    from scripts.tibet_acceptance import rehearsal_catalog
    graph, manifest = rehearsal_catalog(experience_candidates=True)
    original = Catalog.model_validate_json((ROOT/'seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    path = ROOT/'seed/tibet-v2/development-assumptions.json'
    assumptions = json.loads(path.read_text(encoding='utf8'))
    source_hash = hashlib.sha256(path.read_bytes()).hexdigest()
    source_entities = {e.id:e for e in original.entities}
    conflicts = json.loads((ROOT/'docs/tibet-stage1/business-conflicts.json').read_text(encoding='utf8'))['items']
    replaced = []
    for entity in graph.entities:
        if entity.status == 'retired':
            continue
        if entity.id in source_entities and source_entities[entity.id].status != 'retired':
            entity.status = 'approved'
            for fact in entity.facts:
                if fact.status == 'imported':
                    fact.status = 'approved'
        for item in conflicts:
            if item['product_id'] != entity.id:
                continue
            fact = next((f for f in entity.facts if f.id == item['fact_id']), None)
            if fact is None or fact.status == 'retired':
                continue
            key = 'permit' if item['id'].startswith('permit-lead-time:') else 'photography'
            from beta.domain import Evidence
            fact.value = assumptions[key]
            fact.status = 'approved'
            fact.evidence = [Evidence(source_id='development-assumptions-20261129',
                source_kind='business_document', pointer='/'+key, quote=assumptions[key], sha256=source_hash)]
            if key == 'photography':
                # Benefits belong in product inclusions/exclusions, not a dated
                # follow-up campaign key that ordinary service queries miss.
                fact.key = 'excluded'
                fact.value = '不包含藏服寫真。'
                fact.evidence[0].quote = fact.value
                video = fact.model_copy(deep=True)
                video.id = fact.id + '.video'
                video.key = 'included'
                video.value = '贈送旱地拔蔥影片'
                video.evidence[0].quote = video.value
                entity.facts.append(video)
            replaced.append({'entity_id':entity.id,'fact_id':fact.id,'assumption':key})
    for price in graph.prices:
        if price.status != 'retired' and price.audience == 'customer' and price.kind == 'retail' and price.amount is not None:
            price.status = 'approved'
            for condition in price.conditions:
                if condition.status != 'retired': condition.status = 'approved'
            if price.eligibility: price.eligibility.status = 'approved'
            if price.calculation: price.calculation.status = 'approved'
    graph = Catalog.model_validate(graph.model_dump(mode='json'))
    manifest.update(development_assumptions=assumptions, assumption_hash=source_hash,
        replaced_test_facts=replaced, pending_embedded_price_facts=[],
        trial_only=True, business_approved=False,
        limitations=['Configuration-fidelity test, not validation of real supplier terms.',
                     'No real sends, bookings or payments. Missing winter daily source remains unknown.'])
    return graph, manifest
