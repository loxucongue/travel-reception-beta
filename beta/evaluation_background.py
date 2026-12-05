"""Run the same summary and due-task paths between historical customer turns.

Only tasks created by the Beta conversation are eligible. Old production send
jobs are never imported. Each external model call has a durable checkpoint.
"""
from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from beta.db import Job, Record
from beta.business_clock import frozen_business_time
from beta.evaluation_checkpoint import save, collect_followup


def instant(value):
    result=datetime.fromisoformat(value) if isinstance(value,str) else value
    return result.replace(tzinfo=timezone.utc) if result.tzinfo is None else result


async def run_background(sessions, parent_id, key, sid, cutoff, outputs, provider_factory):
    from beta.catalog_runtime import reception
    from beta.memory import summarize
    from beta.followups import prepare_followup
    cutoff=instant(cutoff)
    for _ in range(128):
        with sessions() as db:
            session=db.get(Record,sid)
            tasks=list(db.scalars(select(Job).where(Job.owner==sid,
                Job.status=='evaluation_pending',Job.kind.in_(['summary','followup']))
                .order_by(Job.available_at,Job.id)))
            eligible=[t for t in tasks if t.kind=='summary' or instant(t.available_at)<=cutoff]
            if not eligible:return
            task=eligible[0]
            policy=db.get(Record,session.payload['release_id']).payload['config']['policy']
            clock=(cutoff if task.kind=='summary' else instant(task.available_at)).astimezone(ZoneInfo(policy['timezone']))
            if task.kind=='summary' and task.payload['revision']!=session.revision:
                task.status='cancelled';task.result={'reason':'superseded_summary'};db.commit();continue
            task.status='running'
            kind,tid=task.kind,task.id
            event={'origin':'lifecycle_background','kind':kind,'purpose':task.payload.get('purpose')}
            save(db,key,parent_id,pending={'kind':'background','job_id':tid,
                                           'event':event,'business_time':clock.isoformat()})
            db.commit()
        with frozen_business_time(clock):
            if kind=='summary':await summarize(sessions,tid,provider_factory)
            elif prepare_followup(sessions,tid):await reception(sessions,tid,provider_factory)
        with sessions() as db:
            task=db.get(Job,tid)
            if task.status not in ('completed','cancelled','evaluation_pending'):
                raise ValueError('Background task did not reach a durable outcome')
            output=collect_background(db,tid,sid,event,clock.isoformat())
            outputs.append(output)
            save(db,key,parent_id,dialogue=outputs,pending=None)
            db.commit()
    raise ValueError('Background evaluation task limit reached')


def collect_background(db,tid,sid,event,clock):
    task=db.get(Job,tid)
    if task.kind=='followup':
        output=collect_followup(db,tid,sid,event,clock)
        output['background_task']=output.pop('event')
        return output
    return {'background_task':event,'business_time':clock,'job_id':tid,
            'job_status':task.status,'summary':db.get(Record,sid).payload.get('summary'),
            'assistant_contact_history':db.get(Record,sid).payload.get('assistant_contact_history'),
            'result':task.result}
