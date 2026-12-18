"""Apply explicit rehearsal fact decisions and update dependent introduction references.

No customer language is inspected here. This migration runs before release compilation.
"""
import hashlib
import json
from beta.catalog import Catalog, CatalogFact, Introduction
from beta.catalog_updates import rewrite_introduction_references
from beta.domain import Evidence


def fingerprint(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True).encode()).hexdigest()


def apply_claim_review(graph, review, *, source_id='beta-claim-review-20261205'):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Claim review is for isolated rehearsal only')
    candidate=graph.model_copy(deep=True)
    introductions=[i.model_dump(mode='json') for i in candidate.introductions]
    entities={e.id:e for e in candidate.entities};decisions=[]
    review_hash=fingerprint(review)
    def evidence(pointer,value):
        return Evidence(source_id=source_id,source_kind='operator_review',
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
        value=row['value']
        if (not isinstance(value,(str,dict)) or not value or
                isinstance(value,str) and not value.strip() or not row['reason'].strip()):
            raise ValueError('Review needs content and rationale')
        # Catalogue facts already support JSON values. This is an explicitly
        # reviewed representation, not an automatic interpretation of prose.
        value_quote=value if isinstance(value,str) else json.dumps(value,ensure_ascii=False,sort_keys=True)
        if any(s.scope!=sources[0].scope for s in sources):raise ValueError('Different fact scopes need separate review')
        starts=[s.valid_from for s in sources if s.valid_from];ends=[s.valid_until for s in sources if s.valid_until]
        start=max(starts) if starts else None;end=min(ends) if ends else None
        if start and end and start>end:raise ValueError('Reviewed fact validity has no overlap')
        proof=[e.model_copy(update={'quote':s.value}) for s in sources for e in s.evidence]
        proof.append(evidence(f'/groups/{index}/value',value_quote))
        new=CatalogFact(id=row['id'],key=row['key'],value=row['value'],evidence=proof,
            scope=sources[0].scope.model_copy(update={'product_ids':[entity.id]}),
            valid_from=start,valid_until=end,audience='customer',status='approved')
        originals=[s.model_dump(mode='json') for s in sources]
        refs=rewrite_introduction_references(introductions,entity.id,{s.id:new.id for s in sources},
            evidence(f'/groups/{index}/reason',row['reason']).model_dump(mode='json'))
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
    candidate.introductions=[Introduction.model_validate(i) for i in introductions]
    return Catalog.model_validate(candidate.model_dump(mode='json')),decisions
