"""Clock-controlled rehearsal receipts, no model or external channel."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import timedelta, timezone

import pytest
from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.db import Job, Record, put
from beta.domain import TripNeeds
from beta.followup_context import review_exchange
from beta.followup_schedule import finish_turn
from beta.followups import prepare_followup
from test_au_contact_window import INVITE, START, begin, sessions
from test_followup_context import album
from test_reference_prices import graph


@contextmanager
def request(sessions, mode='sales', *, topics=False, horizon=7):
    config = default_configuration('catalog')
    config['policy'].update(silence_evaluation_enabled=True, followup_opportunities=True,
                            followup_horizon_days=horizon)
    config['modes']['au'] = dict(deepcopy(config['modes']['sales']), contact_followup_minutes=180)
    config['modes'][mode]['value_followup_minutes'] = 15
    data = graph(kind='retail', reference_terms=None, valid_from='2027-01-01',
                 valid_until='2027-12-31').model_dump(mode='json')
    if topics:
        media = album()['catalog']
        data['materials'] = media['materials']
        data['entities'][0].update(material_ids=media['entities'][0]['material_ids'],
                                    facts=media['entities'][0]['facts'])
        config['followup_topics'] = {'r': [
            dict(topic_id='room', when='Lodging', angle='Room layout', material_ids=['room-copy']),
            dict(topic_id='lake', when='Scenery', angle='Different view', material_ids=['lake'], fact_ids=['b']),
            dict(topic_id='detail', when='Highlights', angle='An experience', fact_ids=['b'])]}
    snap = compile_catalog_release(config, data, trial=True)
    with sessions() as db, frozen_business_time(START):
        release = put(db, 'release', snap)
        trip = put(db, 'trip', TripNeeds(customer_id='mock').model_dump(mode='json'))
        s = put(db, 'session', dict(release_id=release.id, trip_id=trip.id, mode=mode))
        guest, job, executor = begin(db, s, snap, '3位成人，无儿童，3月21日拼团多少钱？', START)
        assert executor.execute('update_trip', dict(field='composition', source_id=guest.id,
            state='known', party_composition={'adults':3, 'children':0}, quote='3位成人，无儿童'), 'party')['status']=='success'
        assert executor.execute('quote', dict(product_id='r', departure='2027-03-21', group_type='shared'), 'fare')['offers']
        yield db, job, s, executor, snap


def pending(db, session):
    return db.scalars(select(Job).where(Job.owner==session.id, Job.kind=='followup',
                                        Job.status=='scheduled')).one_or_none()


def complete(db, job, s, executor, snap, *, price=True):
    if price:
        card = executor.execute('present', dict(kind='quote', ids=['r'], quote_source_id='fare',
                                                display_language='zh'), 'card')
        assert card['presentation_id'] and not card['delivery_confirmed']
    result = executor.execute('present', dict(kind='consultation', customer_message='可以一起看看。'), 'reply')
    job.status = 'completed'
    for _ in range(2):  # repeat completion cannot duplicate a review
        finish_turn(db, job, s, snap['config']['policy'], result['message_id'])
    db.commit()
    return pending(db, s)


@pytest.mark.parametrize('mode,price,purpose,delay', [
    ('sales', True, 'contact_invitation', 5),
    ('au', True, 'contact_invitation', 180),
    ('platform', True, 'value_followup', 15),
    ('sales', False, 'value_followup', 15),
])
def test_receipt_mode_and_clock(sessions, mode, price, purpose, delay):
    with request(sessions, mode) as args:
        db, job, s, executor, snap = args
        task = complete(*args, price=price)
        assert task.payload['purpose'] == purpose
        assert bool(task.payload['opportunity']['quote_id']) == (purpose == 'contact_invitation')
        assert task.available_at.replace(tzinfo=timezone.utc) == START + timedelta(minutes=delay)
        assert not db.scalar(select(Record.id).where(Record.kind=='contact_invitation'))


def test_specific_appointment_precedes_short_review(sessions):
    with request(sessions) as args:
        plan = args[3].execute('schedule_followup', dict(purpose='value_followup', timing='explicit',
            due_at=(START + timedelta(hours=6)).isoformat()), 'appointment')
        task = complete(*args)
        assert task.id == plan['job_id'] and 'opportunity' not in task.payload


@pytest.mark.parametrize('change', ['prior_invite', 'changed_mode', 'changed_context', 'declined', 'handoff'])
def test_recheck_at_due_before_evaluating(sessions, change):
    with request(sessions) as args:
        db, job, s, executor, snap = args
        task = complete(*args)
        task.status = 'running'
        if change == 'prior_invite':
            put(db, 'contact_invitation', dict(source_revision=s.revision), owner=s.id)
        elif change == 'changed_mode':
            s.payload = {**s.payload, 'mode':'platform'}
        elif change == 'changed_context':
            trip = db.get(Record, s.payload['trip_id'])
            trip.payload = {**trip.payload, 'composition':{}}
        elif change == 'declined':
            s.payload = {**s.payload, 'communication': {'proactive_permission': dict(
                state='known', value='declined', evidence=[dict(source_id=job.payload['message_id'],
                                                              source_kind='customer_event')])}}
        else:
            s.payload = {**s.payload, 'handoff':True}
        db.commit()
    with frozen_business_time(START + timedelta(minutes=5)), sessions() as db:
        assert not prepare_followup(sessions, task.id)
        assert db.get(Job, task.id).status == 'cancelled'


def wait_at(sessions, task):
    when = task.available_at.replace(tzinfo=timezone.utc)
    with frozen_business_time(when):
        with sessions() as db:
            db.get(Job, task.id).status = 'running'
            db.commit()
        assert prepare_followup(sessions, task.id)
        with sessions() as db:
            current = db.get(Job, task.id)
            s = db.get(Record, current.owner)
            snap = db.get(Record, s.payload['release_id']).payload
            review = review_exchange(db, s, [], [], job=current)['opportunity']
            current.status, current.result = 'completed', dict(action='wait', sent=False)
            finish_turn(db, current, s, snap['config']['policy'])
            db.commit()
            assert not s.payload.get('last_followup_at')
            return review, pending(db, s)


def test_daily_priority_then_new_topic_and_stop(sessions):
    with request(sessions, topics=True) as args:
        db, job, s, executor, snap = args
        put(db, 'presentation', dict(kind='introduction', release_id=s.payload['release_id'],
            product_id='r', next_item_index=2, items=[dict(material_id='room'), dict(fact_id='b')]), owner=s.id)
        short = complete(*args)
    review, daily = wait_at(sessions, short)
    assert review['previously_displayed'] and daily.payload['purpose']=='contact_invitation'
    assert daily.available_at.replace(tzinfo=timezone.utc) == START.replace(hour=20) + timedelta(days=1)
    review, topic = wait_at(sessions, daily)
    assert review['stage']=='daily' and topic.payload['purpose']=='value_followup'
    assert topic.available_at.replace(tzinfo=timezone.utc) == START.replace(hour=20) + timedelta(days=2)
    review, last = wait_at(sessions, topic)
    assert [t['topic_id'] for t in review['options']] == ['lake']
    assert review['options'][0]['previously_shown_fact_ids']==['b']
    assert last is None


def test_daily_does_not_renew_horizon(sessions):
    with request(sessions, horizon=1) as args:
        short = complete(*args)
    assert wait_at(sessions, short)[1] is None


def test_old_price_card_does_not_restart_after_a_new_guest_revision(sessions):
    with request(sessions) as (db, job, s, executor, snap):
        card = executor.execute('present', dict(kind='quote', ids=['r'], quote_source_id='fare',
                                               display_language='zh'), 'card')
        assert card['presentation_id']
        job.status = 'completed'
        s.revision += 1
        _, latest, executor = begin(db, s, snap, '酒店呢？', START)
        task = complete(db, latest, s, executor, snap, price=False)
        assert task.payload['purpose']=='value_followup' and task.payload['opportunity']['quote_id'] is None
    assert wait_at(sessions, task)[1] is None


@pytest.mark.parametrize('has_topics', [False, True])
def test_prior_invitation_only_allows_one_fresh_topic(sessions, has_topics):
    with request(sessions, topics=has_topics) as args:
        db, job, s, executor, snap = args
        put(db, 'contact_invitation', dict(source_revision=s.revision-1), owner=s.id)
        task = complete(*args)
        if not has_topics:
            assert task is None
            return
        assert task.payload['purpose']=='value_followup' and task.payload['opportunity']['stage']=='topic'
        assert task.available_at.replace(tzinfo=timezone.utc) == START.replace(hour=20) + timedelta(days=1)
        task.status = 'running'
        due = CatalogExecutor(db, s, snap, s.revision, origin_job_id=task.id)
        # This is an execution-boundary test, independent of task preparation.
        assert due.execute('present', INVITE, 'again')['reason']=='topic_review_only'
        task.status = 'scheduled'
        db.commit()
    assert wait_at(sessions, task)[1] is None


@pytest.mark.parametrize('distinct', [False, True])
def test_questions_use_distinct_customer_sources(sessions, distinct):
    with request(sessions) as args:
        db, job, s, executor, snap = args
        trip = db.get(Record, s.payload['trip_id'])
        one = db.get(Record, job.payload['message_id'])
        sources = [one, one, one]
        if distinct:
            sources[1:] = [put(db, 'message', dict(role='user', content=text, occurred_at=START.isoformat()),
                               owner=s.id) for text in ['怎么住？', '有接机吗？']]
            job.payload = {**job.payload, 'message_id':sources[-1].id}
        trip.payload = {**trip.payload, 'pending_questions': [
            dict(session_id=s.id, source_id=source.id, status='open', topic=str(i), quote=source.payload['content'])
            for i, source in enumerate(sources)]}
        short = complete(*args, price=False)
    review, daily = wait_at(sessions, short)
    assert review['stage']=='short'
    if distinct:
        assert daily.payload['purpose']=='contact_invitation' and len(daily.payload['opportunity']['question_sources'])==3
    else:
        assert daily is None
