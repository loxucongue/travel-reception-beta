"""Carry source results across turns without treating assistant prose as evidence."""
import json
from sqlalchemy import select
from beta.db import Record

SOURCE_TOOLS={'read_catalog','search_catalog','compare_options','quote','load_skill','calculate_dates'}


def source_context(db,session_id,snapshot,max_chars=48000):
    # Most recent value per tool arguments; bounded indexed per-session query.
    rows=db.scalars(select(Record).where(Record.kind=='tool',Record.owner==session_id)
        .order_by(Record.created_at.desc(),Record.id.desc()).limit(100))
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
