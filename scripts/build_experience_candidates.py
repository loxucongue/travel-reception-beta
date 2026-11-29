"""Build review-only experience views from explicitly selected route facts.

The manifest maintains labels and references, not a second copy of product facts.
No inference of independent sale, combinability, duration or availability.
"""
import json
from pathlib import Path

from beta.catalog import Catalog, Entity
from scripts.audit_tibet_evidence import verify


def build(graph, selections, source_root):
    graph = Catalog.model_validate(graph).model_copy(deep=True)
    by_id = {e.id: e for e in graph.entities}
    for selection in selections:
        route = by_id[selection['route_id']]
        if route.kind != 'route' or route.status in ('conflict', 'retired'):
            raise ValueError('Experience must reference an active source route')
        if selection['id'] in by_id:
            raise ValueError('Duplicate experience ID')
        facts = {f.id: f for f in route.facts}
        selected = [facts[id] for id in selection['fact_ids']]
        if not selected or len(set(selection['fact_ids'])) != len(selected):
            raise ValueError('Select unique source facts')
        evidence, copied = [], []
        for fact in selected:
            if fact.audience != 'customer' or fact.status in ('conflict', 'retired'):
                raise ValueError('Unusable source fact')
            if any(verify(e.model_dump(mode='json'), source_root, fact.value)['status'] != 'source_verified'
                   for e in fact.evidence):
                raise ValueError('Source evidence mismatch')
            if fact.scope.product_ids and route.id not in fact.scope.product_ids:
                raise ValueError('Source fact does not apply to its route')
            scope = fact.scope.model_copy(deep=True)
            scope.product_ids = [selection['id']]
            copied.append(fact.model_copy(update={'id': selection['id'] + ':' + fact.id,
                                                  'scope': scope, 'status': 'imported'}))
            for item in fact.evidence:
                if item not in evidence:
                    evidence.append(item)
        experience = Entity(id=selection['id'], kind='experience', names=selection['names'],
                            aliases=selection.get('aliases', []), facts=copied, evidence=evidence,
                            supplier_id=route.supplier_id, destination_ids=route.destination_ids,
                            source_version=route.source_version, status='imported')
        graph.entities.append(experience)
        by_id[experience.id] = experience
        route.experience_ids.append(experience.id)
    return Catalog.model_validate(graph.model_dump(mode='json'))


if __name__ == '__main__':
    root = Path(__file__).resolve().parents[1]
    manifest = json.loads((root / 'seed/tibet-v2/experience-selections.json').read_text(encoding='utf8'))
    graph = json.loads((root / 'seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    result = build(graph, manifest['selections'], root / 'seed/legacy')
    path = root / 'private/catalog-with-experience-candidates.json'
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json(indent=2), encoding='utf8')
    print(f'{len(manifest["selections"])} pending experience views; source catalogue and releases unchanged')
