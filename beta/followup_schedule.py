"""Model-selected plans, program-calculated timing, atomic turn completion."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from beta.db import Job, Record, uid
from beta.config import Policy
from beta.business_clock import business_now
from beta.communication import followup_block_reason, quote_contact_at
from beta.followups import followup_window


def due_time(args, policy, at, last_followup_at=None, *, mode=None):
    timing=args.get('timing','explicit')
    if timing=='explicit':
        value=datetime.fromisoformat(args['due_at'])
        if value.tzinfo is None or value<=at:raise ValueError('Future time with timezone required')
        return value
    if timing=='after_response':
        delay_key={'value_followup':'value_followup_minutes','contact_invitation':'contact_followup_minutes'}.get(args['purpose'])
        override=(mode or {}).get(delay_key)
        if override is not None:
            return at+timedelta(minutes=override)
        key='followup_alternative_delay_minutes' if args['purpose']=='alternative_introduction' else 'followup_reply_delay_minutes'
        return at+timedelta(minutes=policy.get(key,Policy.model_fields[key].default))
    local=at.astimezone(ZoneInfo(policy.get('timezone','Asia/Taipei')))
    hour,minute=map(int,policy.get('followup_daily_at',Policy.model_fields['followup_daily_at'].default).split(':'))
    value=local.replace(hour=hour,minute=minute,second=0,microsecond=0)
    if value<=local:value+=timedelta(days=1)
    if last_followup_at:
        last=datetime.fromisoformat(last_followup_at).astimezone(local.tzinfo)
        if value.date()<=last.date():value=value+timedelta(days=(last.date()-value.date()).days+1)
    return value


def respect_quote_time(when, purpose, session, config):
    if purpose == 'contact_invitation':
        earliest = quote_contact_at(session.payload, config)
        if earliest:
            return max(when, earliest)
    return when


def cancel(db, task, reason):
    task.status='cancelled';task.result={**(task.result or {}),'sent':False,'reason':reason}
    from beta.human_control import retire_grant
    retire_grant(db,task)
    session=db.get(Record,task.owner)
    if session and (session.payload.get('followup') or {}).get('job_id')==task.id:
        session.payload={**session.payload,'followup':{**session.payload['followup'],'status':'cancelled','reason':reason}}


def arrange(db, session, snapshot, args, origin_job_id=None):
    config=snapshot['config'];policy=config['policy']
    if args['purpose']=='contact_invitation' and not config['modes'][session.payload['mode']]['proactive_contact']:
        return {'status':'not_applicable','reason':'service_mode_disallows_proactive_contact'}
    reason=followup_block_reason(session.payload,args['purpose'],policy)
    if reason:return {'status':'not_applicable','reason':reason}
    if not policy['daily_followups']:return {'status':'not_applicable','reason':'followup_disabled'}
    if args.get('timing')=='after_response' and not origin_job_id:
        return {'status':'not_applicable','reason':'after_response_requires_active_turn'}
    if origin_job_id:
        origin=db.get(Job,origin_job_id)
        if not origin or origin.owner!=session.id or origin.status!='running' or origin.payload.get('revision')!=session.revision:
            return {'status':'not_applicable','reason':'invalid_origin_turn'}
    when=due_time(args,policy,business_now(),session.payload.get('last_followup_at'),
                  mode=config.get('modes',{}).get(session.payload.get('mode')))
    when=respect_quote_time(when,args['purpose'],session,config)
    window=followup_window(db,session,policy,when)
    if not window['allowed']:return {'status':'not_applicable','reason':window['reason'],'window':window}
    active=select(Job).where(Job.kind=='followup',Job.owner==session.id,
        Job.status.in_(['waiting_response','scheduled','queued','running','evaluation_pending']))
    if origin_job_id:active=active.where(Job.id!=origin_job_id)
    if db.scalar(active.limit(1)):
        return {'status':'not_applicable','reason':'followup_already_pending'}
    id=uid()
    state='awaiting_response' if origin_job_id else 'pending'
    task={**args,'job_id':id,'status':state,'source_revision':session.revision,'rehearsal_only':True,
          'due_at':None if origin_job_id else when.isoformat(),'window':window}
    session.payload={**session.payload,'followup':task}
    db.add(Job(id=id,kind='followup',owner=session.id,dedup_key='followup:'+id,
        status='waiting_response' if origin_job_id else 'evaluation_pending' if session.payload.get('evaluation') else 'scheduled',
        available_at=None if origin_job_id else when.astimezone(timezone.utc),
        payload={'revision':session.revision,'purpose':args['purpose'],'schedule':args,'origin_job_id':origin_job_id}))
    return {'status':'success',**{k:v for k,v in task.items() if k!='status'},'execution_state':state}


def finish_turn(db, origin, session, policy, response_id=None):
    """Called in the same transaction as the completed reply/decision."""
    tasks=list(db.scalars(select(Job).where(Job.kind=='followup',Job.owner==session.id,
        Job.status=='waiting_response',Job.payload['origin_job_id'].as_string()==origin.id)))
    for task in tasks:
        reason=None
        if origin.status!='completed' or session.revision!=task.payload['revision'] or session.payload.get('handoff'):
            reason='origin_not_completed_or_superseded'
        elif task.payload['schedule'].get('timing')=='after_response' and not response_id:
            reason='no_completed_reply_for_delay'
        else:
            reason=followup_block_reason(session.payload,task.payload['purpose'],policy)
        if reason:cancel(db,task,reason);continue
        snapshot=db.get(Record,session.payload['release_id']).payload
        mode=snapshot['config']['modes'][session.payload['mode']]
        try:when=due_time(task.payload['schedule'],policy,business_now(),session.payload.get('last_followup_at'),mode=mode)
        except ValueError:cancel(db,task,'explicit_time_elapsed_before_completion');continue
        when=respect_quote_time(when,task.payload['purpose'],session,snapshot['config'])
        window=followup_window(db,session,policy,when)
        if not window['allowed']:cancel(db,task,window['reason']);continue
        task.status='evaluation_pending' if session.payload.get('evaluation') else 'scheduled'
        task.available_at=when.astimezone(timezone.utc)
        task.payload={**task.payload,'response_id':response_id,'window':window}
        session.payload={**session.payload,'followup':{**(session.payload.get('followup') or {}),**task.payload['schedule'],
            'job_id':task.id,'status':'pending','purpose':task.payload['purpose'],'source_revision':session.revision,
            'due_at':when.isoformat(),'response_id':response_id,'window':window,'rehearsal_only':True}}
    # Only a receipt-backed automatic review may advance the finite sequence.
    # An advisor grant or model-selected appointment does not start a chain.
    if (policy.get('followup_opportunities') and origin.kind=='followup'
            and origin.payload.get('opportunity') and not origin.payload.get('silence_evaluation_checked')
            and origin.status=='completed' and origin.owner==session.id
            and origin.payload.get('revision')==session.revision and not session.payload.get('handoff')):
        from beta.followup_opportunities import schedule_review
        origin.payload={**origin.payload,'silence_evaluation_checked':True}
        snapshot=db.get(Record,session.payload['release_id']).payload
        schedule_review(db,session,snapshot,origin,response_id)
        return
    # Optional timing policy, not an intent classifier or a demand to send.
    # An inbound wait may include a closing acknowledgement. It ends this
    # exchange, without revoking consent or cancelling an explicit appointment.
    if (policy.get('silence_evaluation_enabled') and response_id and
            (origin.result or {}).get('action') not in ('wait', 'acknowledgement') and
            origin.kind in ('reception','evaluation_turn') and origin.status=='completed' and
            not origin.payload.get('silence_evaluation_checked') and
            origin.payload.get('trigger') not in ('advisor_supplement','advisor_followup') and
            origin.payload.get('message_id') and origin.payload.get('revision')==session.revision and
            not session.payload.get('handoff')):
        source=db.get(Record,origin.payload['message_id'])
        response=db.get(Record,response_id)
        if (source and source.kind=='message' and source.owner==session.id and source.payload.get('role')=='user' and
                response and response.kind=='message' and response.owner==session.id and response.payload.get('role')=='assistant'):
            origin.payload={**origin.payload,'silence_evaluation_checked':True}
            snapshot=db.get(Record,session.payload['release_id']).payload
            if policy.get('followup_opportunities'):
                from beta.followup_opportunities import schedule_review
                schedule_review(db,session,snapshot,origin,response_id)
                return
            when=due_time({'timing':'after_response','purpose':'value_followup'},policy,business_now(),
                          mode=snapshot['config']['modes'][session.payload['mode']])
            result=arrange(db,session,snapshot,{'purpose':'value_followup','timing':'explicit','due_at':when.isoformat()})
            if result.get('status')=='success':
                task=db.get(Job,result['job_id'])
                task.payload={**task.payload,'response_id':response_id,'scheduling_source':'silence_policy'}


def cancel_orphans(db):
    for task in db.scalars(select(Job).where(Job.kind=='followup',Job.status=='waiting_response')):
        origin=db.get(Job,task.payload.get('origin_job_id'))
        if not origin or origin.status not in ('running','queued'):
            cancel(db,task,'origin_turn_not_completed_atomically')
