"""Shared execution guard; conversation decisions live in catalog_runtime."""
from beta.db import Job, Record
from beta.communication import followup_block_reason


class Superseded(Exception):
    pass


def current(db, job_id):
    job = db.get(Job, job_id, populate_existing=True)
    if job is None or job.status != "running":
        raise Superseded()
    session = db.get(Record, job.owner, populate_existing=True)
    if session is None or session.revision != job.payload["revision"]:
        raise Superseded()
    if job.payload.get('trigger')=='advisor_supplement':
        source=db.get(Record,job.payload.get('advisor_message_id'))
        if not source or source.owner!=session.id or source.kind!='message' or source.payload.get('actor')!='advisor':
            raise Superseded('advisor_supplement_source_missing')
    if session.payload.get('handoff'):
        from beta.human_control import permitted_followup
        if not permitted_followup(db,session,job):raise Superseded()
    if job.kind == 'followup':
        from beta.followups import followup_window
        release=db.get(Record,session.payload['release_id'])
        if release is None or release.kind!='release':raise Superseded('followup_release_missing')
        policy=release.payload['config']['policy']
        reason=followup_block_reason(session.payload,job.payload['purpose'],policy)
        if reason:raise Superseded(reason)
        window=followup_window(db,session,policy)
        if not window['allowed']:raise Superseded(window['reason'])
    return job, session
