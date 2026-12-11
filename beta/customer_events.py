"""Customer-event invalidation shared by interactive and historical entrypoints."""
from sqlalchemy import select
from beta.db import Job, put


def receive_customer(db, session, content, occurred_at):
    """Caller holds the session transaction and handles request idempotency.

    Evaluation orchestration is not a pending customer action. Keep its parent
    job alive while invalidating the same work as the interactive endpoint.
    Human ownership, consent and previously completed messages are preserved.
    """
    db.refresh(session, with_for_update=True)
    pending = select(Job).where(
        Job.owner == session.id,
        Job.kind.in_(['reception', 'evaluation_turn', 'followup', 'summary']),
        Job.status.in_(['queued', 'running', 'scheduled', 'waiting_response', 'evaluation_pending']),
    )
    for job in db.scalars(pending):
        job.status = 'cancelled'
        job.result = {**(job.result or {}), 'sent': False, 'reason': 'customer_superseded'}
    session.revision += 1
    session.payload = {**session.payload, 'followup': None, 'advisor_followup': None}
    return put(db, 'message', {
        'role': 'user', 'content': content, 'revision': session.revision,
        'occurred_at': occurred_at,
    }, owner=session.id)
