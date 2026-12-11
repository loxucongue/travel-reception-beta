"""Durable case boundaries. Never automatically replay an uncertain model call."""
from hashlib import sha256
from beta.db import Record, Job, put


def checkpoint_id(job_id, case_id, repeat):
    return sha256(f'{job_id}:{case_id}:{repeat}'.encode()).hexdigest()


def save(db, key, job_id, **data):
    row = db.get(Record, key)
    if row is None:
        row = put(db, 'evaluation_checkpoint', data, owner=job_id, id=key)
    else:
        row.payload = {**row.payload, **data}
    return row.payload


def collect_turn(db, turn_id, session_id, text):
    from sqlalchemy import select
    from beta.communication import invitation_context
    job = db.get(Job, turn_id)
    session = db.get(Record, session_id)
    traces = [{'record_id':t.id,'name':t.payload['name'], 'arguments':t.payload['arguments'], 'result':t.payload['result']}
              for t in db.scalars(select(Record).where(Record.owner == session_id, Record.kind == 'tool',
                  Record.id.startswith(turn_id+':',autoescape=True)).order_by(Record.created_at,Record.id))]
    message = db.get(Record, job.result['message_id']) if job.result.get('message_id') else None
    plans = [r.payload for r in db.scalars(select(Record).where(
        Record.owner == session_id, Record.kind == 'travel_plan').order_by(Record.created_at, Record.id))]
    return {'input':text, 'output':message.payload['content'] if message else '',
            'job_id':job.id, 'job_status':job.status, 'error':job.error,
            'terminal_action':job.result.get('action'), 'metrics':job.result,
            'communication':session.payload.get('communication', {}),
            'invitation_history':invitation_context(db,session_id),
            'trip':db.get(Record,session.payload['trip_id']).payload,
            'reference_plans':plans, 'tool_evidence':traces,
            'tool_evidence_scope':'Current execution only; earlier steps retain their evidence. Original tool records remain intact.'}


def recover_pending(db, key, parent_id):
    row = db.get(Record, key)
    pending = row.payload.get('pending')
    if not pending:
        return True
    job = db.get(Job, pending['job_id'])
    if job and job.status == 'completed' and pending['kind'] == 'turn':
        output = collect_turn(db, job.id, row.payload['session_id'], pending['input'])
        save(db, key, parent_id, dialogue=[*row.payload['dialogue'], output], pending=None)
        return True
    if job and pending['kind']=='background' and job.status in ('completed','cancelled','failed','interrupted','evaluation_pending'):
        from beta.evaluation_background import collect_background
        output=collect_background(db,job.id,row.payload['session_id'],pending['event'],pending['business_time'])
        save(db,key,parent_id,dialogue=[*row.payload['dialogue'],output],pending=None)
        return True
    if (job and pending['kind'] in ('followup','operator')
            and job.status in ('completed', 'cancelled', 'evaluation_pending')):
        event = pending['event']
        output = collect_followup(db,job.id,row.payload['session_id'],event,pending['business_time'])
        failure = ('Scheduled event did not produce expected execution state'
                   if event.get('expected_status') and event['expected_status'] != job.status else None)
        save(db, key, parent_id, dialogue=[*row.payload['dialogue'], output], pending=None, failure=failure)
        return True
    # A provider may have charged or a tool may have committed before interruption.
    # No speculative retry, and no new conversation replacing the evidence.
    parent = db.get(Job, parent_id)
    parent.status = 'paused'
    parent.result = {**parent.result, 'pause_reason':'interrupted_action_requires_review',
                     'checkpoint_id':key, 'action_job_id':pending['job_id']}
    return False


def collect_followup(db,job_id,session_id,event,business_time):
    output=collect_turn(db,job_id,session_id,'')
    output.pop('input')
    return {**output,'event':event,'business_time':business_time}
