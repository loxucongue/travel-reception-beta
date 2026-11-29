"""Tibet-only new-schema artifact. Source archive/review pack remain intact."""
import json
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.migrate_catalog_v2 import convert

ROOT = Path(__file__).resolve().parents[1]


def build():
    raw = json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
    routes = [r for r in raw['routes'] if r['destinations'] == ['西藏']]
    ids = {r['id'] for r in routes}
    offers = [p for p in raw['offers'] if p['route_id'] in ids]
    materials = json.loads((ROOT/'seed/materials.json').read_text(encoding='utf8'))
    materials = [{**m, 'route_ids': [r for r in m['route_ids'] if r in ids]}
                 for m in materials if ids.intersection(m['route_ids'])]
    graph, reviews = convert({'routes': routes, 'offers': offers}, materials)
    for route in routes:
        if not route.get('itinerary_days'):
            reviews.append({'route_id': route['id'], 'reason': 'daily itinerary not extracted; do not invent modules'})
    return graph, reviews


if __name__ == '__main__':
    graph, reviews = build()
    out = ROOT/'seed/tibet-v2'
    out.mkdir(exist_ok=True)
    (out/'catalog.json').write_text(graph.model_dump_json(indent=2), encoding='utf8')
    (out/'review.json').write_text(json.dumps(reviews,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({'entities':len(graph.entities),'routes':sum(e.kind=='route' for e in graph.entities),
                      'modules':sum(e.kind=='module' for e in graph.entities),'prices':len(graph.prices),
                      'materials':len(graph.materials),'reviews':len(reviews),'approved':sum(e.status=='approved' for e in graph.entities)}))
