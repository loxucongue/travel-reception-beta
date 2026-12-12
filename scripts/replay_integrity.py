"""Replay provenance and ordering gates before any paid model request."""
from datetime import datetime
from sqlalchemy import select
from beta.db import Record, put, uid


def instant(value):
    parsed = datetime.fromisoformat(value.replace('Z', '+00:00'))
    if parsed.tzinfo is None:
        raise ValueError('Source event must have a timezone')
    return parsed


def historical_prefix(case, clock, current_text):
    cutoff = instant(clock)
    prior, excluded = [], []
    timeline = sorted(case['timeline'], key=lambda e: (instant(e['timestamp']), e['source_event']))
    # Consecutive incoming messages may have been grouped into one customer
    # turn. Their earlier pieces must not also be seeded into the prefix.
    candidates=[i for i,e in enumerate(timeline) if instant(e['timestamp'])==cutoff
                and e['direction']=='incoming' and not e['private'] and e['text'].strip()]
    if not candidates:raise ValueError('Current customer turn has no source event')
    pieces=[]; current_events=set(); matched=False
    for event in reversed(timeline[:candidates[-1]+1]):
        if event['private']:continue
        if event['direction']!='incoming':break
        if not event['text'].strip():continue
        pieces.insert(0,event['text']);current_events.add(event['source_event'])
        if '\n'.join(pieces)==current_text:
            matched=True;break
    if not matched:raise ValueError('Grouped customer text differs from its source events')
    for event in timeline:
        if instant(event['timestamp']) >= cutoff or event['source_event'] in current_events:
            continue
        reason = ('private' if event['private'] else
                  'non_dialogue_event' if event['direction'] not in ('incoming', 'outgoing') else
                  'system_attribution' if event['attribution'] == 'system' else
                  'no_text' if not event['text'].strip() else None)
        if reason:
            excluded.append({'source_event':event['source_event'], 'reason':reason})
            continue
        prior.append({'role':'user' if event['direction']=='incoming' else 'assistant',
            'content':event['text'], 'occurred_at':event['timestamp'],
            'source_event':event['source_event'], 'source_attribution':event['attribution'],
            **({'actor':'advisor'} if event['attribution'] in ('manual','inferred_human') else {})})
    return prior, excluded


def seed_history(db, session_id, prior):
    # Real audit timestamps are retained. A stable insertion-order ID resolves
    # equal local clock readings; random IDs must never permute a test prefix.
    rows = [put(db, 'message', entry, owner=session_id,
                id=f'replay-{index:08d}-{uid()}') for index, entry in enumerate(prior)]
    return rows


def assert_history_order(db, session_id, expected_ids):
    actual = list(db.scalars(select(Record.id).where(Record.owner==session_id,
        Record.kind=='message').order_by(Record.created_at, Record.id)))
    if actual != expected_ids:
        raise ValueError('Replay history order differs from source; paid execution forbidden')


def expected_dialogue(rows):
    """Build the wire contract independently of the runtime projection."""
    result = []
    for row in rows[-40:]:
        role = row.payload['role']
        if role == 'user':
            marker = '[event_id=' + row.id + '] '
        elif role == 'assistant':
            marker = '[Advisor reply] ' if row.payload.get('actor') == 'advisor' else '[Assistant reply] '
            marker += '[Prior wording only · claims unverified] '
        else:
            raise ValueError('Unrecognized replay speaker')
        result.append({'role':role, 'content':marker + row.payload['content']})
    return result


def assert_wire_prefix(body, expected):
    """Check actual provider input, excluding the system and current tool loop."""
    actual = body['messages'][1:1+len(expected)]
    actual = [{'role':m['role'], 'content':m.get('content','')} for m in actual]
    if actual != expected:
        raise ValueError('Actual model dialogue differs from frozen replay prefix')
