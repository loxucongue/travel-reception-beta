"""Link a transit estimate to the traveller's own dates, without assuming the legs connect."""
from datetime import date


def event_collision(args, previous, proposed):
    """Changing a date and changing *which event* a date represents are different writes."""
    before = previous.get('value')
    required = args.get('replaces_event_id')
    roles = [v.get('meaning') if isinstance(v,dict) else None for v in (before,proposed)]
    changes_role = (args['field']=='dates' and previous.get('state')=='known'
                    and all(r and r!='unspecified' for r in roles) and roles[0]!=roles[1])
    if changes_role:
        prior = next((e for e in reversed(previous.get('evidence',[]))
                      if e.get('source_kind')=='customer_event' and e.get('source_id')), None)
        if prior and prior['source_id']==required:
            return
        return dict(status='conflict',reason='date_event_conflict',retryable=True,state_changed=False,
                    recorded_event=prior,recorded_meaning=roles[0],proposed_meaning=roles[1],
                    correction='Nothing changed. Save the new leg under a different topic and check '
                               'how the two legs connect. Only if the guest corrected the meaning '
                               'of this same event, retry with replaces_event_id=recorded_event.source_id.')
    if required is not None:
        return dict(status='conflict',reason='date_event_changed',retryable=True,state_changed=False,
                    correction='No corresponding event to replace. Recheck the current topic and source.')


def _dated_events(trip):
    """Unambiguous guest dates only. A query, search result or seller quote is never an anchor."""
    for claim in (trip.get('dates') or {}).values():
        value = claim.get('value')
        if claim.get('state') != 'known' or not isinstance(value, dict):
            continue
        alternatives = value.get('alternatives') or []
        window = value.get('meaning')=='arrival' and value.get('relation')=='window'
        if len(alternatives)!=(2 if window else 1):
            continue
        anchors=[]
        for option in alternatives:
            if not isinstance(option,dict):
                break
            parts=[option.get(k) for k in ('year','month','day')]
            if not all(type(p) is int for p in parts):
                break
            try:
                anchors.append(date(*parts))
            except (ValueError, OverflowError):
                break
        if len(anchors)!=len(alternatives) or (window and anchors[1]<=anchors[0]):
            continue
        day=anchors[0]
        src = next((s for s in reversed(claim.get('evidence', []))
                    if s.get('source_kind')=='customer_event' and s.get('source_id') and s.get('quote')),None)
        if not src:
            continue
        yield {'day':day.isoformat(),'source_id':src['source_id'],'meaning':value.get('meaning'),
               'relation':value.get('relation'), 'place':value.get('place'),
               'words':src['quote'], 'revision':claim.get('updated_event_revision')}


def arrival_to_check(trip, departure):
    """Find an earlier *statement*, not automatically an earlier connection.

    The model must decide if both events belong to the same journey. A single
    guest statement about arriving elsewhere after this departure is not a
    conflict. Never quote a customer-written place in a composed message.
    """
    events=list(_dated_events(trip))
    fixed=('approximate','alternatives')
    leaving=[e for e in events if e['meaning']=='departure' and e['day']==departure
             and e['relation'] in fixed and type(e['revision']) is int]
    if len(leaving)!=1:
        return
    event=leaving[0]
    earlier=[e for e in events if e['meaning']=='arrival' and e['relation'] in (*fixed,'window')
             and type(e['revision']) is int and e['revision']<event['revision']
             and e['day']>departure and e['source_id']!=event['source_id']]
    if len(earlier)==1:
        return {'previous_arrival':earlier[0], 'possible_departure':event}


def _public_pair(pair):
    return {k:{'event_id':e['source_id'], 'date':e['day'],
               **({'earliest_only':True} if e['relation']=='window' else {})} for k,e in pair.items()}


def suggested_connection(trip, departure):
    pair=arrival_to_check(trip, departure)
    if pair:
        return _public_pair(pair)


def connection_questions(trip):
    """Rebuild possible ordering problems even if a question was already sent.

    Only the guest can resolve how two legs relate. A receipt that we asked
    about them is useful for avoiding repetition, never proof of a change.
    """
    days = {e['day'] for e in _dated_events(trip) if e['meaning'] == 'departure'}
    return [pair for day in sorted(days) if (pair := suggested_connection(trip, day))]


def window_question(earliest, start, en, hans):
    # Never promote a bound to a confirmed day or assert that the legs connect.
    if en:
        return (f'If the earliest you can arrive is {earliest}, that would be after {start}. '
                'Would you be arriving earlier for this departure?')
    if hans:
        return f'如果最早 {earliest} 才到，就赶不上 {start} 这一程了。您前一段也打算提前吗？'
    return f'如果最早 {earliest} 才到，就趕不上 {start} 這一程了。您前一段也打算提前嗎？'


def connection_preview(old, start, en, hans):
    if en:
        return (f'You mentioned arriving on {old}. If that comes before the {start} departure, '
                'those dates don’t line up. Would you also be arriving earlier?')
    if hans:
        return (f'您前面提到 {old} 才到，如果要先到再赶 {start} 这一程，时间就对不上啦。'
                '前一段也会跟着提前吗？')
    return (f'您前面提到 {old} 才到，如果要先到再趕 {start} 這一程，時間就對不上啦。'
            '前一段也會跟著提前嗎？')


def verified_connection(db, session, departure):
    """Recheck source ownership, revision-bound claims and exact excerpts at display time."""
    from beta.db import Record
    trip=db.get(Record,session.payload['trip_id'])
    pair=arrival_to_check(trip.payload, departure)
    if pair:
        for e in pair.values():
            source=db.get(Record,e['source_id'])
            if (not source or source.owner!=session.id or source.kind!='message'
                    or source.payload.get('role')!='user' or e['words'] not in source.payload.get('content','')):
                return
        return _public_pair(pair)
