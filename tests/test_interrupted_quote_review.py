"""Rehearsal-only interrupted quote opportunities and revocation checks."""
from datetime import timedelta, timezone

import pytest

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.customer_events import receive_customer
from beta.db import Job, Record, put
from beta.followups import prepare_followup
from beta.followup_schedule import finish_turn
from test_followup_opportunities import START, complete, pending, request, sessions, wait_at


def respond(args, *, bubbles=1, after=2):
    db, _, s, _, snapshot = args
    at = START + timedelta(minutes=after)
    with frozen_business_time(at):
        for _ in range(bubbles):
            source = receive_customer(db, s, '团费包含哪些？', at.isoformat())
        origin = Job(kind='reception', owner=s.id, dedup_key=source.id, status='running',
                     payload={'revision':s.revision, 'message_id':source.id})
        db.add(origin)
        db.flush()
        executor = CatalogExecutor(db, s, snapshot, s.revision, origin_job_id=origin.id)
        reply = executor.execute('present', dict(kind='consultation', customer_message='团费的细项可以分开看。'),
                                 'reply-' + origin.id)
        origin.status = 'completed'
        finish_turn(db, origin, s, snapshot['config']['policy'], reply['message_id'])
        db.commit()
        return pending(db, s)


@pytest.mark.parametrize('bubbles', [1, 3])
def test_new_review_after_answer_not_permission_to_repeat_quote(sessions, bubbles):
    with request(sessions) as args:
        original = complete(*args)
        task = respond(args, bubbles=bubbles)
        assert original.status == 'cancelled' and original.result['reason'] == 'customer_superseded'
        assert task.id != original.id and task.payload['opportunity']['interrupted_review_id'] == original.id
        assert task.payload['purpose'] == 'contact_invitation'
        assert task.available_at.replace(tzinfo=timezone.utc) == START + timedelta(minutes=7)
    review, later = wait_at(sessions, task)
    assert review['interrupted_by_guest'] and later is None


@pytest.mark.parametrize('change', ['changed_price', 'already_invited', 'late', 'another_turn',
                                    'open', 'external_decline', 'pause', 'market'])
def test_new_review_must_not_revive_stale_or_disallowed_contact(sessions, change):
    with request(sessions) as args:
        db, job, s, _, _ = args
        complete(*args)
        trip = db.get(Record, s.payload['trip_id'])
        if change == 'changed_price':
            trip.payload = {**trip.payload, 'composition': {}}
        elif change == 'already_invited':
            put(db, 'contact_invitation', dict(source_revision=s.revision), owner=s.id)
        elif change == 'open':
            trip.payload = {**trip.payload, 'pending_questions': [
                dict(session_id=s.id, product_id='r', status='open', source_id=job.payload['message_id'],
                     quote='多少钱')]}
        elif change in ('pause', 'external_decline'):
            field = 'external_consent' if change == 'external_decline' else 'proactive_permission'
            s.payload = {**s.payload, 'communication': {field: dict(
                state='known', value='declined', evidence=[dict(source_id=job.payload['message_id'],
                                                               source_kind='customer_event')])}}
        elif change == 'another_turn':
            assert respond(args).payload['purpose'] == 'contact_invitation'
        elif change == 'market':
            s.payload = {**s.payload, 'market':'changed'}
        db.commit()
        task = respond(args, after=6 if change == 'late' else 3)
        assert task is None or task.payload['purpose'] == 'value_followup'


def test_prior_proof_rechecked_at_due(sessions):
    with request(sessions) as args:
        db, _, s, _, _ = args
        original = complete(*args)
        task = respond(args)
        task.status = 'running'
        original.result = {'reason':'operator_or_customer_superseded'}
        db.commit()
    with frozen_business_time(START + timedelta(minutes=7)), sessions() as db:
        assert not prepare_followup(sessions, task.id)
        assert db.get(Job, task.id).result['reason'] == 'interrupted_review_changed'
