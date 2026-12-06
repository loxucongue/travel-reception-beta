"""Import human-inspected material facts into an isolated catalogue candidate.

This is a source migration, not a reception-time semantic rule. Original assets,
facts and module claims remain in the decision record. Unknown is not absent.
"""
import hashlib
from pathlib import Path

from beta.catalog import Catalog, CatalogFact, Scope
from beta.domain import Claim, Evidence


def apply_material_facts(graph, review, blob_root):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Material extraction requires isolated trial approval')
    candidate = graph.model_copy(deep=True)
    entities = {e.id: e for e in candidate.entities}
    materials = {m.id: m for m in candidate.materials}
    root = Path(blob_root).resolve()
    decisions = []
    for row in review['products']:
        product = entities[row['product_id']]
        material = materials[row['material_id']]
        path = (root / material.blob_path).resolve()
        if not path.is_relative_to(root) or material.id not in product.material_ids:
            raise ValueError('Material must belong to this product and storage root')
        if (material.status != 'approved' or material.sha256 != row['sha256'] or
                hashlib.sha256(path.read_bytes()).hexdigest() != row['sha256']):
            raise ValueError('Reviewed material changed')
        seen = set()
        proof = []
        values = []
        module_changes = []
        for item in row['overnights']:
            mid = item['module_id']
            if mid not in product.module_ids or mid in seen:
                raise ValueError('Day must belong to this route exactly once')
            seen.add(mid)
            module = entities[mid]
            if module.overnight.state != 'unknown':
                raise ValueError('Existing overnight claim needs conflict review')
            if not all(item.get(k, '').strip() for k in ('pointer', 'source_text', 'property', 'place')):
                raise ValueError('Extraction needs source location and actual hotel text')
            ev = Evidence(source_id=material.id, source_kind='business_document',
                          sha256=material.sha256, pointer=item['pointer'], quote=item['source_text'])
            # Preserve wording/ratings in the source quote. Do not turn an
            # advertised oxygen label into a verified specification or guarantee.
            value = {'place': item['place'], 'property': item['property'],
                     'basis': 'published itinerary reference, not confirmed reservation',
                     'room_type': None, 'oxygen_specification': None}
            module_changes.append({'id': mid, 'before': module.overnight.model_dump(mode='json')})
            module.overnight = Claim(state='known', value=value, evidence=[ev])
            values.append(f"{item['pointer']}: {item['place']}，{item['property']}")
            proof.append(ev)
        fid = row['fact_id']
        if any(f.id == fid for f in product.facts) or not values:
            raise ValueError('Extraction requires a new nonempty fact')
        fact = CatalogFact(id=fid, key='hotel', value='原行程海报逐日住宿参考：' + '；'.join(values) +
            '。以上为海报计划，不代表实时订房、保证入住或已核实的供氧规格。',
            evidence=proof, audience='customer', status='approved',
            scope=Scope(product_ids=[product.id], supplier_ids=[product.supplier_id] if product.supplier_id else []))
        product.facts.append(fact)
        decisions.append({'product_id': product.id, 'material_id': material.id,
                          'sha256': material.sha256, 'fact': fact.model_dump(mode='json'),
                          'module_changes': module_changes, 'business_approved': False})
    return Catalog.model_validate(candidate.model_dump(mode='json')), decisions
