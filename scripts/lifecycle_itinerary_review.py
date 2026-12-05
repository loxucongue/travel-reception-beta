"""Compile reviewed source day spans; no runtime text classification or inferred logistics."""
import hashlib
import json
from beta.catalog import Entity,CatalogFact
from beta.domain import Claim


def apply_itinerary_review(graph,review):
    if review.get('schema_version')!=2 or not review.get('trial_only') or review.get('business_approved'):
        raise ValueError('Only rehearsal itinerary review is authorized')
    entities={e.id:e for e in graph.entities};changes=[];seen=set()
    for row in review['items']:
        route=entities[row['product_id']]
        if route.kind!='route' or route.module_ids or route.id in seen:
            raise ValueError('Review needs an unconverted route, not duplicate or existing modules')
        seen.add(route.id)
        source_facts={f.id:f for f in route.facts}
        sources={}
        for expected in row['sources']:
            source=source_facts[expected['fact_id']]
            raw=source.model_dump(mode='json')
            if hashlib.sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True).encode()).hexdigest()!=expected['sha256']:
                raise ValueError('Itinerary source changed; review again')
            if source.audience!='customer' or source.status!='approved' or not isinstance(source.value,str):
                raise ValueError('Only approved customer source text can supply day modules')
            if source.id in sources:raise ValueError('Duplicate source reference')
            sources[source.id]=source
        if not sources:raise ValueError('A reviewed schedule needs source facts')
        days=row['days']
        if (route.duration_days.state!='known' or type(route.duration_days.value) is not int
                or [d['day'] for d in days]!=list(range(1,route.duration_days.value+1))):
            raise ValueError('Review must explicitly cover every day in source order')
        modules=[];last={};used=set()
        for day in days:
            id=route.id+'-day-'+str(day['day'])
            if id in entities:raise ValueError('Day module already exists')
            proof=[];facts=[];activities=[]
            for index,segment in enumerate(day['segments']):
                if segment['fact_id'] not in sources:raise ValueError('Unreviewed schedule source')
                source=sources[segment['fact_id']]
                span=segment['source_span'];activity=segment['activities'];labels=segment['labels']
                at=source.value.find(span)
                if not span or at<=last.get(source.id,-1) or not activity or activity not in span or not labels or any(not l or l not in activity for l in labels):
                    raise ValueError('Day and activity labels must be ordered exact source spans')
                last[source.id]=at;used.add(source.id);activities.append(activity)
                evidence=[e.model_copy(update={'quote':span}) for e in source.evidence]
                proof.extend(evidence)
                for key,value in [('activities',activity),('activity_labels',labels)]:
                    facts.append(CatalogFact(id=f'{id}-{index}-{key}',key=key,value=value,evidence=evidence,
                        scope=source.scope.model_copy(update={'product_ids':[id]}),audience='customer',status='approved',
                        valid_from=source.valid_from,valid_until=source.valid_until))
            # An empty day is an explicit position in the known product duration,
            # not an inferred service. No arrival/departure/hotel is fabricated.
            duration_proof=proof or route.duration_days.evidence
            modules.append(Entity(id=id,kind='module',names={'zh':f'第{day["day"]}天','en':f'Day {day["day"]}'},
                summary='\n'.join(activities),supplier_id=route.supplier_id,destination_ids=route.destination_ids,
                facts=facts,evidence=duration_proof,status='approved',source_version=route.source_version,
                duration_days=Claim(state='known',value=1,evidence=duration_proof)))
        if used!=sources.keys():raise ValueError('Reviewed sources must be used explicitly')
        changes.append((route,sources,modules,row))
    decisions=[]
    for route,sources,modules,row in changes:
        route.module_ids=[m.id for m in modules];graph.entities.extend(modules)
        decisions.append({'product_id':route.id,'original_facts':[source.model_dump(mode='json') for source in sources.values()],
            'modules':[m.model_dump(mode='json') for m in modules],
            'reason':row['reason'],'business_approved':False,
            'unknowns_preserved':['overnight','transport','start_place','end_place','independent_sale','combination']})
    return decisions
