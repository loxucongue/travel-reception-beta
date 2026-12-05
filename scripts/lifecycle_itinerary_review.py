"""Compile reviewed source day spans; no runtime text classification or inferred logistics."""
import hashlib
import json
from beta.catalog import Entity,CatalogFact
from beta.domain import Claim


def apply_itinerary_review(graph,review):
    if not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Only rehearsal itinerary review is authorized')
    entities={e.id:e for e in graph.entities};changes=[];seen=set()
    for row in review['items']:
        route=entities[row['product_id']]
        if route.kind!='route' or route.module_ids or route.id in seen:
            raise ValueError('Review needs an unconverted route, not duplicate or existing modules')
        seen.add(route.id)
        source=next(f for f in route.facts if f.id==row['fact_id'])
        raw=source.model_dump(mode='json')
        if hashlib.sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True).encode()).hexdigest()!=row['fact_sha256']:
            raise ValueError('Itinerary source changed; review again')
        if source.audience!='customer' or source.status!='approved' or not isinstance(source.value,str):
            raise ValueError('Only approved customer source text can supply day modules')
        days=row['days']
        if (route.duration_days.state!='known' or type(route.duration_days.value) is not int
                or [d['day'] for d in days]!=list(range(1,route.duration_days.value+1))):
            raise ValueError('Review must explicitly cover every day in source order')
        modules=[];last=-1
        for day in days:
            span=day['source_span'];activity=day['activities'];labels=day['labels']
            at=source.value.find(span)
            if not span or at<=last or not activity or activity not in span or not labels or any(not l or l not in activity for l in labels):
                raise ValueError('Day and activity labels must be ordered exact source spans')
            last=at
            id=route.id+'-day-'+str(day['day'])
            if id in entities:raise ValueError('Day module already exists')
            proof=[e.model_copy(update={'quote':span}) for e in source.evidence]
            facts=[CatalogFact(id=id+'-activities',key='activities',value=activity,evidence=proof,
                scope=source.scope.model_copy(update={'product_ids':[id]}),audience='customer',status='approved',
                valid_from=source.valid_from,valid_until=source.valid_until),
                CatalogFact(id=id+'-labels',key='activity_labels',value=labels,evidence=proof,
                scope=source.scope.model_copy(update={'product_ids':[id]}),audience='customer',status='approved',
                valid_from=source.valid_from,valid_until=source.valid_until)]
            modules.append(Entity(id=id,kind='module',names={'zh':f'第{day["day"]}天','en':f'Day {day["day"]}'},
                summary=activity,supplier_id=route.supplier_id,destination_ids=route.destination_ids,
                facts=facts,evidence=proof,status='approved',source_version=route.source_version,
                duration_days=Claim(state='known',value=1,evidence=proof)))
        changes.append((route,source,modules,row))
    decisions=[]
    for route,source,modules,row in changes:
        route.module_ids=[m.id for m in modules];graph.entities.extend(modules)
        decisions.append({'product_id':route.id,'original_fact':source.model_dump(mode='json'),
            'modules':[m.model_dump(mode='json') for m in modules],
            'reason':row['reason'],'business_approved':False,
            'unknowns_preserved':['overnight','transport','start_place','end_place','independent_sale','combination']})
    return decisions
