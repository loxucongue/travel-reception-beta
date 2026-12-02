"""One due-task eligibility path shared by the worker and rehearsal evaluation."""
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
from beta.db import Job, Record
from beta.business_clock import business_now
from beta.communication import followup_block_reason


def prepare_followup(sessions, job_id):
    ready = False
    with sessions() as db:
        job = db.get(Job, job_id)
        if not job or job.kind != 'followup' or job.status != 'running':
            return False
        session = db.get(Record, job.owner)
        if not session or session.revision != job.payload['revision'] or session.payload.get('handoff'):
            job.status = 'cancelled'
            job.result = {'sent':False, 'reason':'conversation_superseded_or_handed_off'}
        else:
            config = db.get(Record, session.payload['release_id']).payload['config']
            policy = config['policy']
            local = business_now().astimezone(ZoneInfo(policy['timezone']))
            start, end = policy['quiet_start'], policy['quiet_end']
            quiet = (start <= local.hour < end) if start < end else (local.hour >= start or local.hour < end) if start != end else False
            last = session.payload.get('last_followup_at')
            same_day = last and datetime.fromisoformat(last).astimezone(local.tzinfo).date() == local.date()
            blocked = followup_block_reason(session.payload, job.payload['purpose'])
            if blocked:
                job.status = 'cancelled'; job.result = {'sent':False, 'reason':blocked}
            elif same_day or not policy['daily_followups'] or (job.payload['purpose'] == 'contact_invitation' and not config['modes'][session.payload['mode']]['proactive_contact']):
                job.status = 'cancelled'; job.result = {'sent':False, 'reason':'current_policy'}
            elif quiet:
                job.status = 'evaluation_pending' if session.payload.get('evaluation') else 'scheduled'; job.available_at = (business_now() + timedelta(minutes=30)).astimezone(timezone.utc); job.lease_until = None
            else:
                ready = True
        db.commit()
    return ready
