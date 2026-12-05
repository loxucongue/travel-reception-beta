"""Apply explicit engineering-reviewed activity spans; never infer a visit at runtime."""
import hashlib
import json

from beta.catalog import CatalogFact


def apply_activity_review(graph, review):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Activity review is authorized for engineering rehearsal only')
    entities={e.id:e for e in graph.entities}
    decisions=[]
    for row in review['items']:
        module=entities[row['module_id']]
        if module.kind!='module':raise ValueError('Activity spans require a module')
        fact=next(f for f in module.facts if f.id==row['fact_id'])
        raw=json.dumps(fact.model_dump(mode='json'),ensure_ascii=False,sort_keys=True)
        if hashlib.sha256(raw.encode('utf8')).hexdigest()!=row['fact_sha256']:
            raise ValueError('Activity source changed; review again')
        if fact.key!='activities' or not isinstance(fact.value,str) or not row['labels']:
            raise ValueError('Only reviewed activity text spans are supported')
        if len(set(row['labels']))!=len(row['labels']) or any(not label or label not in fact.value for label in row['labels']):
            raise ValueError('Every activity label must be an exact nonempty original span')
        if fact.audience!='customer' or fact.status!='approved':
            raise ValueError('Activity source must be customer-visible in this trial')
        id=fact.id+':reviewed-labels'
        if any(f.id==id or f.key=='activity_labels' for f in module.facts):
            raise ValueError('Activity labels already exist; resolve instead of accumulating')
        derived=CatalogFact(id=id,key='activity_labels',value=row['labels'],
            evidence=fact.evidence,scope=fact.scope,audience=fact.audience,status='approved',
            valid_from=fact.valid_from,valid_until=fact.valid_until)
        module.facts.append(derived)
        decisions.append({'module_id':module.id,'source_fact':fact.model_dump(mode='json'),
            'derived_fact_id':id,'reviewed_labels':row['labels'],'reason':row['reason'],
            'business_approved':False})
    return decisions
