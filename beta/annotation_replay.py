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
    start = next((i for i in range(target - 1, -1, -1)
                  if events[i]['kind'] == 'message' and events[i]['data']['role'] == 'user'), None)
    if start is None:
        raise ValueError('Proactive annotations need a scheduled-event replay; no customer turn to replay')
    # A proactive response following an already answered customer message is not
    # a second answer to that message. Do not silently misrepresent this case.
    if any(e['kind'] == 'message' and e['data']['role'] == 'assistant'
           for e in events[start + 1:target]):
        raise ValueError('Annotated response has no new customer turn; scheduled-event replay required')
    prefix = events[:start]
    history = [e for e in prefix if e['kind'] == 'message' and e['data']['role'] in ('user', 'assistant')]
    indices = {e['id']: i for i, e in enumerate(history)}
    event_order = {e['id']: i for i,e in enumerate(prefix)}
    claims = {}
    plans = {}
    plan_sources = {}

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
        'turns': [events[start]['data']['content']],
        'rubric': annotation['reason'] + '\n' + annotation['expected'],
        'critical': True, 'held_out': False,
        'fixture': {'history': [{'role':e['data']['role'], 'content':e['data']['content']} for e in history],
                    'replay_claims': list(claims.values()), 'replay_plans':list(plans.values()),
                    'plan_constraint_sources':plan_sources},
        'replay_scope': {'target_message_id': annotation['message_id'],
                         'source_message_id': events[start]['id'],
                         'state': 'customer claims reconstructed before the triggering message',
                         'restored_plans':len(plans),
                         'not_restored': ['cached tools', 'pending tasks', 'summaries'],
                         'later_events_excluded': len(events) - target - 1},
    }
