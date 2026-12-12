"""Authenticated operator events and narrow, single-task followup authority."""
import hashlib
from datetime import timedelta, timezone
from sqlalchemy import select
from beta.db import Job, Record, put, uid
from beta.business_clock import business_now
from beta.communication import followup_block_reason
from beta.followups import followup_window

ADVISOR_TOOLS={'read_history','search_catalog','read_catalog','compare_options','quote','load_skill','calculate_dates','present','wait','handoff'}
ACTIVE=['queued','running','scheduled','waiting_response','evaluation_pending']


def retire_grant(db,job):
    session=db.get(Record,job.owner)
    if session and (session.payload.get('advisor_followup') or {}).get('job_id')==job.id:
        session.payload={**session.payload,'advisor_followup':None}


def permitted_followup(db,session,job):
    grant=session.payload.get('advisor_followup') or {}
    if not (session.payload.get('handoff') and job and job.kind=='followup' and job.status=='running'
            and job.payload.get('purpose')=='advisor_followup' and grant.get('job_id')==job.id
            and grant.get('revision')==session.revision==job.payload.get('revision')):
        return False
    source=db.get(Record,grant.get('advisor_message_id'))
    due=job.available_at
    if due and due.tzinfo is None:due=due.replace(tzinfo=timezone.utc)
    return bool(source and source.kind=='message' and source.owner==session.id
        and source.payload.get('actor')=='advisor' and due and business_now()>=due)


def cancel_active(db,session):
    for job in db.scalars(select(Job).where(Job.owner==session.id,Job.status.in_(ACTIVE))):
        job.status='cancelled';job.result={**job.result,'sent':False,'reason':'operator_or_customer_superseded'}


def operate(db,session,actor_id,body):
    db.refresh(session,with_for_update=True)
    event_id=hashlib.sha256((session.id+':'+body['request_id']).encode()).hexdigest()
    previous=db.get(Record,event_id)
    request={'actor_id':actor_id,**body}
    if previous:
        if previous.kind!='operator_event' or previous.owner!=session.id or previous.payload['request']!=request:
            raise ValueError('Operator request id conflict')
        return previous.payload['result']
    if session.revision!=body['revision']:raise ValueError('Conversation changed; refresh before applying control')
    action=body['action'];content=body.get('content','').strip()
    if action in ('advisor_reply','advisor_supplement') and not content:raise ValueError('Advisor reply needs content')
    if action=='advisor_supplement':
        if session.payload.get('handoff'):raise ValueError('Human control is active; explicitly resume AI before using a supplement')
        customer=db.scalar(select(Record).where(Record.owner==session.id,Record.kind=='message',
            Record.payload['role'].as_string()=='user').order_by(Record.created_at.desc(),Record.id.desc()).limit(1))
        if customer is None:raise ValueError('A supplement needs a customer conversation')
    cancel_active(db,session)
    session.revision+=1
    session.payload={**session.payload,'followup':None,'advisor_followup':None}
    result={'action':action,'revision':session.revision,'rehearsal_only':True,'job_id':None}
    if action in ('takeover','advisor_reply'):
        session.payload={**session.payload,'handoff':'Operator advisor control'}
        from beta.consultation import transfer
        transfer(db,session,actor_id)
    if action in ('advisor_reply','advisor_supplement'):
        message=put(db,'message',{'role':'assistant','actor':'advisor','content':content,'actor_id':actor_id,
            'occurred_at':business_now().isoformat(),'revision':session.revision,'rehearsal_only':True},owner=session.id)
        result['message_id']=message.id
    if action=='advisor_supplement':
        job=Job(kind='reception',owner=session.id,dedup_key='advisor-supplement:'+event_id,
            payload={'revision':session.revision,'message_id':customer.id,'trigger':'advisor_supplement','advisor_message_id':message.id})
        db.add(job);db.flush();result['job_id']=job.id
    elif action=='advisor_reply':
        policy=db.get(Record,session.payload['release_id']).payload['config']['policy']
        due=business_now()+timedelta(minutes=policy.get('advisor_followup_delay_minutes',30))
        reason=followup_block_reason(session.payload,'advisor_followup',policy)
        window=followup_window(db,session,policy,due)
        if not policy.get('advisor_followup_enabled',True) or not policy['daily_followups']:
            reason='advisor_followup_disabled'
        elif not window['allowed']:reason=window['reason']
        if reason:result['followup_not_scheduled']=reason
        else:
            id=uid()
            db.add(Job(id=id,kind='followup',owner=session.id,dedup_key='advisor-followup:'+message.id,
                status='evaluation_pending' if session.payload.get('evaluation') else 'scheduled',available_at=due.astimezone(timezone.utc),
                payload={'revision':session.revision,'purpose':'advisor_followup','advisor_message_id':message.id}))
            grant={'job_id':id,'revision':session.revision,'advisor_message_id':message.id,'due_at':due.isoformat()}
            session.payload={**session.payload,'advisor_followup':grant,'followup':{
                'job_id':id,'purpose':'advisor_followup','status':'pending','due_at':due.isoformat(),'source_revision':session.revision}}
            result['followup_job_id']=id
    elif action=='resume_ai':
        session.payload={**session.payload,'handoff':None,'handoff_card':None}
        last=db.scalar(select(Record).where(Record.owner==session.id,Record.kind=='message').order_by(Record.created_at.desc(),Record.id.desc()).limit(1))
        if last and last.payload.get('role')=='user':
            job=Job(kind='reception',owner=session.id,dedup_key='operator-resume:'+event_id,
                payload={'revision':session.revision,'message_id':last.id})
            db.add(job);db.flush();result['job_id']=job.id
    elif action!='takeover':raise ValueError('Unknown operator action')
    put(db,'operator_event',{'request':request,'result':result,'occurred_at':business_now().isoformat()},owner=session.id,id=event_id)
    return result
