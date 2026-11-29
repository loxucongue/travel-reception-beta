"""Tibet-only new-schema artifact. Source archive/review pack remain intact."""
import json
import re
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from scripts.migrate_catalog_v2 import convert
from beta.catalog import CatalogFact

ROOT = Path(__file__).resolve().parents[1]


def explicit_daily_blocks(text, expected_days, evidence):
    """Parse standalone D1/D2 source headings only; do not infer daily boundaries."""
    headings = list(re.finditer(r'^D([1-9][0-9]*)\s*$', text, re.MULTILINE))
    if [int(m[1]) for m in headings] != list(range(1, expected_days + 1)):
        return []
    days = []
    for index, match in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(text)
        raw = text[match.end():end].strip()
        if not raw:
            return []
        days.append({'day': index + 1, 'activities': raw, 'raw_day_text': True,
                     'evidence': evidence})
    return days


def build():
    raw = json.loads((ROOT/'seed/catalog-separated.json').read_text(encoding='utf8'))
    routes = [r for r in raw['routes'] if r['destinations'] == ['西藏']]
    for route in routes:
        if route.get('itinerary_days'):
            continue
        candidates = [explicit_daily_blocks(f['text'], route['days'], f['evidence'])
                      for f in route['facts']]
        candidates = [c for c in candidates if c]
        if len(candidates) == 1:
            route['itinerary_days'] = candidates[0]
    ids = {r['id'] for r in routes}
    offers = [p for p in raw['offers'] if p['route_id'] in ids]
    materials = json.loads((ROOT/'seed/materials.json').read_text(encoding='utf8'))
    materials = [{**m, 'route_ids': [r for r in m['route_ids'] if r in ids]}
                 for m in materials if ids.intersection(m['route_ids'])]
    graph, reviews = convert({'routes': routes, 'offers': offers}, materials)
    visual_file=ROOT/'seed/tibet-v2/visual-daily-extractions.json'
    if visual_file.exists():
        from scripts.visual_daily_candidates import apply_visual_daily_candidates
        reviews.extend(apply_visual_daily_candidates(graph,json.loads(visual_file.read_text(encoding='utf8')),materials))
    # Source uses the explicit Chinese enumeration separator. Preserve each literal
    # segment; no synonym matching, stop inference or customer-language rules.
    for module in graph.entities:
        if module.kind!='module':continue
        activities=next((f for f in module.facts if f.key=='activities' and isinstance(f.value,str)),None)
        if activities:
            labels=[s.strip() for s in activities.value.split('、') if s.strip()]
            module.facts.append(CatalogFact(id=module.id+'-activity-labels',key='activity_labels',value=labels,
                evidence=activities.evidence,audience='customer',status=activities.status))
    for route in routes:
        if not next(e for e in graph.entities if e.id==route['id']).module_ids:
            reviews.append({'route_id': route['id'], 'reason': 'daily itinerary not extracted; do not invent modules'})
    decision_file = ROOT/'seed/tibet-v2/separation-review.json'
    if decision_file.exists():
        for decision in json.loads(decision_file.read_text(encoding='utf8'))['decisions']:
            entity = next(e for e in graph.entities if e.id == decision['entity_id'])
            fact = next(f for f in entity.facts if f.id == decision['fact_id'])
            if fact.value != decision['expected_value'] or fact.evidence[0].sha256 != decision['source_sha256']:
                raise ValueError('Separation review is stale; review the changed source')
            if decision['classification'] != 'method_candidate':
                raise ValueError('Unknown separation classification')
            entity.facts = [f for f in entity.facts if f.id != fact.id]
            reviews.append({'entity_id':entity.id, 'fact_id':fact.id, 'reason':decision['reason'],
                            'classification':'method_candidate', 'original':fact.model_dump(mode='json'),
                            'status':'pending_review'})
    financial_file=ROOT/'seed/tibet-v2/financial-separation.json'
    if financial_file.exists():
        from scripts.financial_separation import apply_financial_separation
        reviews.extend(apply_financial_separation(graph,json.loads(financial_file.read_text(encoding='utf8'))))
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
