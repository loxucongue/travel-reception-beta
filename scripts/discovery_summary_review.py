"""Populate existing discovery summaries from exact, reviewed public facts.

This is a trial data transformation, not a reception keyword rule. No facts,
prices, capabilities or approval states are changed.
"""
from beta.config import digest


def apply_discovery_summaries(graph, review):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Explicit trial review required')
    entities={entity.id:entity for entity in graph.entities}
    decisions=[];prepared=[];seen=set()
    for item in review['items']:
        id=item['product_id']
        if id in seen or id not in entities:
            raise ValueError('Duplicate or missing summary product')
        seen.add(id);entity=entities[id]
        if entity.summary!=item['expected_summary']:
            raise ValueError('Existing summary changed; review again')
        facts={f.id:f for f in entity.facts};parts=[];sources=[]
        for ref in item['facts']:
            fact=facts.get(ref['id'])
            if not fact or digest(fact.model_dump(mode='json'))!=ref['sha256']:
                raise ValueError('Summary source changed; review again')
            if (fact.status!='approved' or fact.audience!='customer' or
                not isinstance(fact.value,str) or not fact.value.strip() or
                fact.valid_from or fact.valid_until or fact.scope.service_modes or
                fact.scope.supplier_ids or fact.scope.destination_ids or
                fact.scope.product_ids and fact.scope.product_ids!=[id]):
                raise ValueError('Summary requires public, approved, product-local unconditional facts')
            if fact.value not in parts:parts.append(fact.value)
            sources.extend(e.model_dump(mode='json') for e in fact.evidence)
        if not parts:raise ValueError('Summary facts required')
        summary='\n'.join(parts)
        if len(summary)>2000:raise ValueError('Discovery summary too long; select fewer complete facts')
        prepared.append((entity,summary))
        decisions.append({'product_id':id,'original_summary':entity.summary,'summary':summary,
                          'source_fact_ids':[ref['id'] for ref in item['facts']],
                          'evidence':sources,'business_approved':False})
    for entity,summary in prepared:entity.summary=summary
    return decisions
