"""Carry source results across turns without treating assistant prose as evidence."""
import json
from sqlalchemy import select, or_, and_
from beta.db import Record

SOURCE_TOOLS={'read_catalog','search_catalog','compare_options','quote','load_skill','calculate_dates'}


def read_history(db, session_id, before_event_id='', limit=10):
    query=select(Record).where(Record.owner==session_id,Record.kind=='message')
    if before_event_id:
        cursor=db.get(Record,before_event_id)
        if not cursor or cursor.owner!=session_id or cursor.kind!='message':
            raise ValueError('History cursor must be a message in this conversation')
        query=query.where(or_(Record.created_at<cursor.created_at,
                             and_(Record.created_at==cursor.created_at,Record.id<cursor.id)))
    rows=list(db.scalars(query.order_by(Record.created_at.desc(),Record.id.desc()).limit(limit+1)))
    more=len(rows)>limit
    page=rows[:limit]
    return {'status':'success','messages':[
        {'event_id':r.id,'role':r.payload['role'],'content':r.payload['content'],
         'created_at':r.created_at.isoformat()} for r in reversed(page)],
        'has_older':more,'next_before_event_id':page[-1].id if more else None,
        'scope':'Current conversation messages only. Assistant statements prove prior communication, not product truth or completed external actions. Customer corrections take precedence over earlier needs.'}


def consultation_state(trip, communication):
    """Project stored needs, not storage defaults, into model context.

    Only an untouched unknown claim is omitted. An explicit undecided/refused
    answer, false value, source revision or correction remains visible. The
    original records are never mutated and remain the authoritative history.
    """
    from copy import deepcopy
    from beta.domain import Claim
    empty_claim = Claim().model_dump(mode='json')

    def project(value):
        result = {}
        for key, item in value.items():
            if key in ('schema_version', 'customer_id', 'conversation_ids'):
                continue
            if item == empty_claim or item == [] or item == {}:
                continue
            result[key] = deepcopy(item)
        return result

    return {'trip': project(trip), 'communication': project(communication),
            'state_note': 'These are persisted notes as of their evidence and revision, not an interpretation of the latest dialogue. Reconcile new customer statements and active alternatives with update_trip before describing them as recorded. A product year is not a customer-confirmed year. Omitted fields have no recorded information. Undecided, declined and inferred claims remain explicit; do not infer a customer preference from missing data.'}


def source_context(db,session_id,snapshot,max_chars=12000):
    # Most recent value per tool arguments; bounded indexed per-session query.
    rows=list(db.scalars(select(Record).where(Record.kind=='tool',Record.owner==session_id)
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(100)))
    # Loaded methods remain active across turns. New price tables must not
    # silently evict them. Within each group keep recency order; this does not
    # infer relevance or select a product on the model's behalf.
    rows.sort(key=lambda row: row.payload.get('name') != 'load_skill')
    seen=set();entries=[];omitted=[];used=0
    for row in rows:
        p=row.payload
        if p.get('name') not in SOURCE_TOOLS or p.get('result',{}).get('status')!='success':continue
        if p.get('release_digest')!=snapshot['digest']:continue
        key=json.dumps([p['name'],p['arguments']],sort_keys=True)
        if key in seen:continue
        seen.add(key)
        entry={'tool':p['name'],'arguments':p['arguments'],'result':p['result'],'source_call_id':row.id}
        size=len(json.dumps(entry,ensure_ascii=False))
        if used+size>max_chars:omitted.append({'tool':p['name'],'arguments':p['arguments']});continue
        used+=size;entries.append(entry)
    return {'release_digest':snapshot['digest'],'sources':entries,'omitted_reload_if_needed':omitted}
