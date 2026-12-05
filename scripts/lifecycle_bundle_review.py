"""Move explicitly reviewed alternative bundles out of a standard product.

Data migration only. No customer text, region dispatch or answer interception.
"""
from beta.catalog import Catalog, Entity, CatalogFact
from scripts.lifecycle_claim_review import fingerprint


def apply_bundle_review(graph, review):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Bundle review is isolated engineering data, not production approval')
    candidate=graph.model_copy(deep=True)
    entities={e.id:e for e in candidate.entities}
    decisions=[]
    for row in review['bundles']:
        source=entities[row['source_product_id']]
        facts={f.id:f for f in source.facts}
        originals=[facts[s['id']] for s in row['sources']]
        if not originals or len({f.id for f in originals})!=len(originals):
            raise ValueError('Bundle source list must be nonempty and unique')
        for fact,expected in zip(originals,row['sources']):
            if fact.status!='approved' or fingerprint(fact.model_dump(mode='json'))!=expected['sha256']:
                raise ValueError('Bundle source changed; re-review before migrating')
        source_ids={f.id for f in originals}
        if any(i.kind=='fact' and i.reference_id in source_ids for p in candidate.introductions
               if p.product_id==source.id and p.status=='approved' for i in p.items):
            raise ValueError('An active introduction still uses the moved facts; review it explicitly')
        additions=[Entity.model_validate(e) for e in row['entities']]
        new_ids={e.id for e in additions}
        if len(new_ids)!=len(additions) or new_ids & entities.keys():
            raise ValueError('Bundle identities must be new and unique')
        allowed={(p.source_id,p.sha256) for f in originals for p in f.evidence}
        for entity in additions:
            if (entity.kind!='module' or entity.supplier_id!=source.supplier_id
                or entity.destination_ids!=source.destination_ids
                or entity.offer_ids or entity.material_ids or entity.experience_ids
                or entity.independent_sale!='unknown' or entity.combination!='unknown'):
                raise ValueError('Alternative modules cannot inherit prices, sale rights or unreviewed associations')
            if set(entity.module_ids)-new_ids:
                raise ValueError('Bundle child modules must belong to this reviewed bundle')
            for fact in entity.facts:
                if fact.scope.product_ids!=[entity.id]:raise ValueError('Alternative fact escaped its entity scope')
            proofs=list(entity.evidence)
            for fact in entity.facts:proofs.extend(fact.evidence)
            for field in ('duration_days','overnight','transport','start_place','end_place'):
                proofs.extend(getattr(entity,field).evidence)
            for proof in proofs:
                if proof.source_kind=='operator_review':
                    if proof.source_id!=review['review_id']:raise ValueError('Unknown review source')
                elif (proof.source_id,proof.sha256) not in allowed or (proof.quote and not any(
                    isinstance(f.value,str) and proof.quote in f.value for f in originals)):
                    raise ValueError('Alternative module evidence must trace to the reviewed source facts')
        link=CatalogFact.model_validate(row['source_link'])
        if link.scope.product_ids!=[source.id] or link.id in facts:
            raise ValueError('Invalid alternative-reference scope or ID')
        if row['root_module_id'] not in new_ids:
            raise ValueError('Missing root alternative module')
        if not isinstance(link.value,dict) or link.value.get('entity_id')!=row['root_module_id']:
            raise ValueError('Alternative-reference target mismatch')
        before=[f.model_dump(mode='json') for f in originals]
        for fact in originals:fact.status='retired'
        source.facts.append(link)
        candidate.entities.extend(additions)
        entities.update({e.id:e for e in additions})
        decisions.append({'source_product_id':source.id,'originals':before,
            'root_module_id':row['root_module_id'],'new_entity_ids':sorted(new_ids),
            'source_link':link.model_dump(mode='json'),'reason':row['reason'],
            'business_approved':False,'review_digest':fingerprint(review)})
    return Catalog.model_validate(candidate.model_dump(mode='json')),decisions
