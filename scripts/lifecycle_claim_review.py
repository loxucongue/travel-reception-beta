"""Apply explicit rehearsal fact decisions and update dependent introduction references.

No customer language is inspected here. This migration runs before release compilation.
"""
import hashlib
import json
from beta.catalog import Catalog, CatalogFact
from beta.domain import Evidence


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def apply_claim_review(graph, review):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Claim review is for isolated rehearsal only')
    candidate=graph.model_copy(deep=True)
    entities={e.id:e for e in candidate.entities};decisions=[]
    review_hash=fingerprint(review)
    def evidence(pointer,value):
        return Evidence(source_id='beta-claim-review-20261205',source_kind='operator_review',
            sha256=review_hash,pointer=pointer,quote=value)
    for index,row in enumerate(review['groups']):
        entity=entities[row['product_id']];facts={f.id:f for f in entity.facts}
        sources=[facts[s['id']] for s in row['sources']]
        if not sources or len({s.id for s in sources})!=len(sources) or row['id'] in facts:
            raise ValueError('Review needs unique sources and a new fact ID')
        for source,expected in zip(sources,row['sources']):
            if (source.status!='approved' or source.audience!='customer' or
                not isinstance(source.value,str) or fingerprint(source.model_dump(mode='json'))!=expected['sha256']):
                raise ValueError('Reviewed claim source changed')
        if not row['value'].strip() or not row['reason'].strip():raise ValueError('Review needs content and rationale')
        if any(s.scope!=sources[0].scope for s in sources):raise ValueError('Different fact scopes need separate review')
        starts=[s.valid_from for s in sources if s.valid_from];ends=[s.valid_until for s in sources if s.valid_until]
        start=max(starts) if starts else None;end=min(ends) if ends else None
        if start and end and start>end:raise ValueError('Reviewed fact validity has no overlap')
        proof=[e.model_copy(update={'quote':s.value}) for s in sources for e in s.evidence]
        proof.append(evidence(f'/groups/{index}/value',row['value']))
        new=CatalogFact(id=row['id'],key=row['key'],value=row['value'],evidence=proof,
            scope=sources[0].scope.model_copy(update={'product_ids':[entity.id]}),
            valid_from=start,valid_until=end,audience='customer',status='approved')
        originals=[s.model_dump(mode='json') for s in sources];ids={s.id for s in sources};refs=[]
        for intro in candidate.introductions:
            if intro.product_id!=entity.id:continue
            changed=False;original_intro=intro.model_dump(mode='json')
            for item in intro.items:
                if item.kind=='fact' and item.reference_id in ids:
                    refs.append({'introduction_id':intro.id,'item_id':item.id,'old_reference':item.reference_id,'new_reference':new.id})
                    item.reference_id=new.id;changed=True
            if changed:
                intro.version=fingerprint({'previous_version':intro.version,'review':review_hash,'items':[i.model_dump(mode='json') for i in intro.items]})
                intro.evidence.append(evidence(f'/groups/{index}/reason',row['reason']))
                # Keep the full old package to prove order and image references did not change.
                refs.append({'original_introduction':original_intro})
        for source in sources:source.status='retired'
        entity.facts.append(new)
        decisions.append({'product_id':entity.id,'originals':originals,'new_fact':new.model_dump(mode='json'),
            'introduction_changes':refs,'reason':row['reason'],'business_approved':False})
    materials={m.id:m for m in candidate.materials}
    for index,row in enumerate(review.get('materials',[])):
        material=materials[row['id']];original=material.model_dump(mode='json')
        if fingerprint(original)!=row['sha256']:raise ValueError('Reviewed material source changed')
        material.caption=row['caption'];material.evidence.append(evidence(f'/materials/{index}/caption',row['caption']))
        decisions.append({'material_id':material.id,'original':original,'updated':material.model_dump(mode='json'),
                          'reason':row['reason'],'business_approved':False})
    return Catalog.model_validate(candidate.model_dump(mode='json')),decisions
