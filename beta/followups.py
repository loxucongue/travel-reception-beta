"""One due-task eligibility path shared by the worker and rehearsal evaluation."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from sqlalchemy import select
from beta.db import Job, Record
from beta.business_clock import business_now
from beta.communication import followup_block_reason
from beta.config import Policy


def followup_window(db, session, policy, at=None):
    """Only customer events renew the business horizon; replies/tools do not."""
    message=db.scalar(select(Record).where(Record.owner==session.id,Record.kind=='message',
        Record.payload['role'].as_string()=='user').order_by(Record.created_at.desc(),Record.id.desc()).limit(1))
    if message is None:
        return {'allowed':False,'reason':'customer_message_required_for_followup'}
    raw=message.payload.get('occurred_at')
    try:
        source_time=datetime.fromisoformat(raw) if raw else message.created_at
        if not raw and source_time.tzinfo is None:source_time=source_time.replace(tzinfo=timezone.utc)
        if source_time.tzinfo is None:raise ValueError('Missing customer timezone')
    except (ValueError,TypeError):
        return {'allowed':False,'reason':'customer_event_time_invalid','source_event_id':message.id}
    # The release compiler validates policy. Read only this boundary here;
    # unrelated timeout/call-budget fields do not belong in time eligibility.
    days=policy.get('followup_horizon_days',Policy.model_fields['followup_horizon_days'].default)
    deadline=source_time+timedelta(days=days)
    moment=at or business_now()
    return {'allowed':moment<deadline,'reason':None if moment<deadline else 'followup_horizon_expired',
            'source_event_id':message.id,'last_customer_at':source_time.isoformat(),
            'expires_at':deadline.isoformat(),'horizon_days':days,
            'scope':'Time horizon only; consent, service mode, human control, quiet hours and daily limits still apply. Not channel availability.'}


def prepare_followup(sessions, job_id):
    ready = False
    with sessions() as db:
        job = db.get(Job, job_id)
        if not job or job.kind != 'followup' or job.status != 'running':
            return False
        session = db.get(Record, job.owner)
        from beta.human_control import permitted_followup
        if not session or session.revision != job.payload['revision'] or (session.payload.get('handoff') and not permitted_followup(db,session,job)):
            job.status = 'cancelled'
            job.result = {'sent':False, 'reason':'conversation_superseded_or_handed_off'}
        else:
            snapshot = db.get(Record, session.payload['release_id']).payload
            config = snapshot['config']
            policy = config['policy']
            local = business_now().astimezone(ZoneInfo(policy['timezone']))
            start, end = policy['quiet_start'], policy['quiet_end']
            quiet = (start <= local.hour < end) if start < end else (local.hour >= start or local.hour < end) if start != end else False
            last = session.payload.get('last_followup_at')
            same_day = last and datetime.fromisoformat(last).astimezone(local.tzinfo).date() == local.date()
            blocked = followup_block_reason(session.payload, job.payload['purpose'],policy)
            window=followup_window(db,session,policy)
            if job.payload.get('opportunity') and not blocked and window['allowed']:
                from beta.followup_opportunities import review_block
                blocked = review_block(db, session, snapshot, job, window['source_event_id'])
            if not window['allowed']:
                job.status='cancelled';job.result={'sent':False,'reason':window['reason'],'window':window}
                session.payload={**session.payload,'followup':{'status':'cancelled','reason':window['reason']}}
            elif blocked:
                job.status = 'cancelled'; job.result = {'sent':False, 'reason':blocked}
            elif same_day or not policy['daily_followups'] or (job.payload['purpose'] == 'contact_invitation' and not config['modes'][session.payload['mode']]['proactive_contact']):
                job.status = 'cancelled'; job.result = {'sent':False, 'reason':'current_policy'}
            elif job.payload.get('opportunity') and job.available_at and job.available_at.replace(tzinfo=timezone.utc) > business_now():
                # Do not treat a prematurely claimed job as a due opportunity.
                job.status = 'evaluation_pending' if session.payload.get('evaluation') else 'scheduled'
                job.lease_until = None
            elif quiet:
                job.status = 'evaluation_pending' if session.payload.get('evaluation') else 'scheduled'; job.available_at = (business_now() + timedelta(minutes=30)).astimezone(timezone.utc); job.lease_until = None
            else:
                ready = True
        if job.status=='cancelled':
            from beta.followup_schedule import cancel
            cancel(db,job,job.result['reason'])
        db.commit()
    return ready
