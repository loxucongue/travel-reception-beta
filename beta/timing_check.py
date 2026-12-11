"""Calendar comparison, not semantic interpretation or itinerary approval."""
from datetime import date
from beta.db import Record
from beta.domain import TripNeeds, TravelDateChoices


def compare_date(value, candidate):
    choices=TravelDateChoices.model_validate(value)
    result={'meaning':choices.meaning,'place':choices.place,'relation':choices.relation,
            'candidate_date':candidate.isoformat(),'constraint':choices.model_dump(mode='json')}
    if any(item.year is None or item.day is None for item in choices.alternatives):
        return {**result,'status':'insufficient_data','reason':'incomplete_calendar_date'}
    anchors=[date(item.year,item.month,item.day) for item in choices.alternatives]
    offsets=[(candidate-anchor).days for anchor in anchors]
    result['offset_days_from_stated_dates']=offsets
    if choices.meaning=='unspecified':
        return {**result,'status':'insufficient_data','reason':'event_meaning_unspecified'}
    if choices.relation=='approximate':
        return {**result,'status':'insufficient_data','reason':'approximate_tolerance_not_specified'}
    if choices.relation=='window':match=anchors[0]<=candidate<=anchors[1]
    elif choices.relation=='not_before':match=candidate>=anchors[0]
    elif choices.relation=='not_after':match=candidate<=anchors[0]
    else:match=candidate in anchors
    return {**result,'status':'success' if match else 'conflict',
            'calendar_match':match,'reason':'within_stated_dates' if match else 'outside_stated_dates'}


def check_timing(db,session,trip,proposals):
    needs=TripNeeds.model_validate(trip.payload)
    results=[]
    for proposal in proposals:
        topic=proposal['topic'];claim=needs.dates.get(topic)
        item={'topic':topic,'candidate_date':proposal['candidate_date'].isoformat()}
        if claim is None or claim.state in ('unknown','declined','superseded'):
            results.append({**item,'status':'insufficient_data','reason':'current_timing_constraint_unavailable'})
            continue
        # Check source ownership before exposing any claim or quotation.
        valid=bool(claim.evidence)
        for evidence in claim.evidence:
            source=db.get(Record,evidence.source_id)
            if (evidence.source_kind!='customer_event' or not source or source.kind!='message'
                or source.owner!=session.id or source.payload.get('role')!='user'
                or not evidence.quote or evidence.quote not in source.payload.get('content','')):
                valid=False;break
        if not valid:
            results.append({**item,'status':'insufficient_data','reason':'customer_source_not_verified'})
            continue
        comparison=compare_date(claim.value,proposal['candidate_date'])
        if claim.state=='inferred':
            match=comparison.pop('calendar_match',None)
            comparison={**comparison,'conditional_calendar_match':match,
                        'status':'needs_customer_confirmation','reason':'timing_is_inferred'}
        results.append({**item,**comparison,'claim_state':claim.state,
                        'evidence':[e.model_dump(mode='json') for e in claim.evidence]})
    statuses={item['status'] for item in results}
    status=next((s for s in ('conflict','needs_customer_confirmation','insufficient_data') if s in statuses),'success')
    return {'status':status,'checks':results,'source_revision':session.revision,
            'trip_revision':trip.revision,'state_changed':False,
            'scope':'Only the selected event and saved customer constraint are compared. This does not confirm transport, inventory, overall itinerary feasibility or acceptance of changed dates.'}
