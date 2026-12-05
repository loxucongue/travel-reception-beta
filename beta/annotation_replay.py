"""Replay the annotated decision, never regenerate its historical conversation."""
from copy import deepcopy


def annotated_case(annotation):
    snapshot = annotation['snapshot']
    events = snapshot['events']
    target = next((i for i, e in enumerate(events)
                   if e['id'] == annotation['message_id'] and e['kind'] == 'message'
                   and e['data']['role'] == 'assistant'), None)
    if target is None:
        raise ValueError('Annotated response is absent from the frozen snapshot')
    marker_id=events[target]['data'].get('decision_start_id')
    trigger=None
    if marker_id:
        start=next((i for i,e in enumerate(events[:target]) if e['id']==marker_id and e['kind']=='decision_start'),None)
        if start is None:
            raise ValueError('Scheduled decision boundary is absent from the frozen snapshot')
        trigger=events[start]['data']
        if trigger.get('kind') not in ('followup','advisor_supplement') or trigger.get('job_id')!=events[target]['data'].get('job_id'):
            raise ValueError('Scheduled decision boundary does not match the annotated response')
        if any(e['kind']=='message' and e['data']['role']=='user' for e in events[start+1:target]):
            raise ValueError('Customer message superseded the scheduled decision')
        if snapshot.get('release') and trigger.get('release_id')!=snapshot['release']['id']:
            raise ValueError('Scheduled decision release differs from frozen release')
        from beta.evaluation_fixtures import DueEvent,AdvisorSupplementEvent
        advisor_index=None
        if trigger['kind']=='advisor_supplement' or trigger['purpose']=='advisor_followup':
            prior=[e for e in events[:start] if e['kind']=='message']
            advisor_index=next((i for i,e in enumerate(prior) if e['id']==trigger.get('advisor_message_id')
                and e['data'].get('actor')=='advisor' and e['data']['role']=='assistant'),None)
            if advisor_index is None:raise ValueError('Scheduled advisor permission source is absent')
        if trigger['kind']=='advisor_supplement':
            due=AdvisorSupplementEvent(kind='advisor_supplement',advance_minutes=1,
                advisor_history_index=advisor_index,business_time=trigger['business_time'])
        else:
            due=DueEvent(kind='followup',purpose=trigger['purpose'],advance_minutes=1,
                         advisor_history_index=advisor_index,
                         business_time=trigger['business_time'])
        if due.business_time is None or due.business_time.tzinfo is None:
            raise ValueError('Scheduled replay requires an explicit timezone')
    else:
        start = next((i for i in range(target - 1, -1, -1)
                  if events[i]['kind'] == 'message' and events[i]['data']['role'] == 'user'), None)
    if start is None:
        raise ValueError('Proactive annotations need a scheduled-event replay; no customer turn to replay')
    # A proactive response following an already answered customer message is not
    # a second answer to that message. Do not silently misrepresent this case.
    if not trigger and any(e['kind'] == 'message' and e['data']['role'] == 'assistant'
           for e in events[start + 1:target]):
        raise ValueError('Annotated response has no new customer turn; scheduled-event replay required')
    prefix = events[:start]
    history = [e for e in prefix if e['kind'] == 'message' and e['data']['role'] in ('user', 'assistant')]
    indices = {e['id']: i for i, e in enumerate(history)}
    event_order = {e['id']: i for i,e in enumerate(prefix)}
    claims = {}
    plans = {}
    plan_sources = {}
    contact_quotes=[]

    def customer_sources(claim, before):
        sources=[]
        for evidence in claim['evidence']:
            index=indices.get(evidence['source_id'])
            if (index is None or event_order[evidence['source_id']]>=event_order[before]
                    or history[index]['data']['role']!='user'
                    or evidence['source_kind']!='customer_event'
                    or not evidence['quote'] or evidence['quote'] not in history[index]['data']['content']):
                raise ValueError('Replay claim has missing or invalid customer evidence')
            sources.append({'history_index':index,'quote':evidence['quote']})
        return sources
    for event in prefix:
        if event['kind']=='memory_checkpoint':
            saved=event['data']['assistant_contact_history']
            if snapshot.get('release') and saved['release_id']!=snapshot['release']['id']:
                continue
            latest=[]
            for item in saved['contact_quotes']:
                index=indices.get(item['message_id'])
                if (index is None or history[index]['data']['role']!='assistant'
                    or event_order[item['message_id']]>=event_order[event['id']]
                    or not item['quote'].strip() or item['quote'] not in history[index]['data']['content']):
                    raise ValueError('Contact-memory replay needs a prior assistant source quotation')
                latest.append({'history_index':index,'quote':item['quote']})
            contact_quotes=latest
        if event['kind']=='tool' and event['data'].get('name')=='revise_plan':
            result=event['data'].get('result',{})
            if result.get('status')=='success':
                from beta.catalog import TravelPlan
                plan=TravelPlan.model_validate(result['plan']).model_dump(mode='json')
                plan_sources[plan['id']]={key:customer_sources(claim,event['id']) for key,claim in plan['constraints'].items()}
                plans[plan['id']]=plan
        if event['kind'] not in ('need_change', 'communication_change'):
            continue
        data = event['data']
        claim = deepcopy(data['after'])
        sources = customer_sources(claim,event['id'])
        domain = 'trip' if event['kind'] == 'need_change' else 'communication'
        topic = data.get('topic', '')
        claims[(domain, data['field'], topic)] = {
            'domain': domain, 'field': data['field'], 'topic': topic,
            'value': claim['value'], 'state': claim['state'], 'sources': sources}
    return {
        'id': 'annotated-original', 'mode': snapshot['session']['data']['mode'],
        'turns': [] if trigger else [events[start]['data']['content']],
        'rubric': annotation['reason'] + '\n' + annotation['expected'],
        'critical': True, 'held_out': False,
        'fixture': {'history': [{'role':e['data']['role'], 'content':e['data']['content'],
                                **({'actor':'advisor'} if e['data'].get('actor')=='advisor' else {}),
                                **({'occurred_at':e['data']['occurred_at']} if e['data'].get('occurred_at') else {})} for e in history],
                    'replay_claims': list(claims.values()), 'replay_plans':list(plans.values()),
                    'plan_constraint_sources':plan_sources,
                    'replay_contact_quotes':contact_quotes,
                    **({'events':[due.model_dump(mode='json')],
                        'last_followup_at':trigger.get('last_followup_at')} if trigger else {})},
        'replay_scope': {'target_message_id': annotation['message_id'],
                         'source_message_id': None if trigger else events[start]['id'],
                         'decision_event_id':events[start]['id'] if trigger else None,
                         'state': 'claims reconstructed before the scheduled decision' if trigger else 'customer claims reconstructed before the triggering message',
                         'restored_plans':len(plans),
                         'restored_contact_quotes':len(contact_quotes),
                         'not_restored': ['cached tools', 'pending tasks', 'summaries'],
                         'later_events_excluded': len(events) - target - 1},
    }
