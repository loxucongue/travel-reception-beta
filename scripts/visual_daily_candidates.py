"""Apply traceable image transcriptions as unapproved catalogue candidates."""
from beta.catalog import Entity, CatalogFact
from beta.domain import Claim, Evidence


def apply_visual_daily_candidates(graph, document, materials):
    # Validate the complete batch before exposing any additions to the caller.
    candidate=graph.model_copy(deep=True)
    reviews=_apply(candidate,document,materials)
    graph.entities=candidate.entities
    return reviews


def _apply(graph, document, materials):
    if document['status'] != 'pending_business_review':
        raise ValueError('Visual import must remain unapproved')
    reviews=[]
    for extraction in document['routes']:
        route=next(e for e in graph.entities if e.id==extraction['route_id'])
        material=next(m for m in materials if m['id']==extraction['material_id'])
        if material['sha256']!=extraction['sha256'] or route.id not in material['route_ids']:
            raise ValueError('Visual source changed or belongs to another product')
        if route.module_ids:
            raise ValueError('Existing daily evidence requires explicit conflict review')
        days=extraction['days']
        if [d['day'] for d in days]!=list(range(1,route.duration_days.value+1)):
            raise ValueError('Incomplete image day sequence')
        for day in days:
            def evidence(field):
                return [Evidence(source_id=material['id'],source_kind='business_document',
                    sha256=material['sha256'],pointer=f"image:DAY{day['day']:02d}/{field}",quote=day[field])]
            module_id=f"{route.id}-day-{day['day']}"
            fact=CatalogFact(id=module_id+'-activities',key='activities',value=day['activities'],
                evidence=evidence('activities'),audience='customer',status='imported')
            overnight=Claim(value=day['overnight'],state='known',evidence=evidence('overnight')) if day.get('overnight') else Claim()
            graph.entities.append(Entity(id=module_id,kind='module',names={'zh':f"第{day['day']}天"},
                supplier_id=route.supplier_id,destination_ids=route.destination_ids,
                source_version=route.source_version,status='imported',facts=[fact],
                evidence=evidence('activities'),overnight=overnight))
            route.module_ids.append(module_id)
        reviews.append({'route_id':route.id,'classification':'visual_daily_candidate',
            'status':'pending_review','material_id':material['id'],'sha256':material['sha256'],
            'reason':'Image itinerary transcribed; seasonal applicability and supplier claims require business review',
            'notes':extraction['review_notes']})
    return reviews
