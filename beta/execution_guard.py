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
    if session is None or session.revision != job.payload["revision"] or session.payload.get("handoff"):
        raise Superseded()
    if job.kind == 'followup' and followup_block_reason(session.payload, job.payload['purpose']):
        raise Superseded()
    if job.kind == 'followup':
        from beta.followups import followup_window
        release=db.get(Record,session.payload['release_id'])
        window=followup_window(db,session,release.payload['config']['policy'])
        if not window['allowed']:raise Superseded(window['reason'])
    return job, session
