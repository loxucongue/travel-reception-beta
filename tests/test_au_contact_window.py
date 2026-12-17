"""F097/F129. Exercise post-quote contact timing with synthetic data and a local executor only."""
from contextlib import contextmanager
from copy import deepcopy
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.db import Base, Job, Record, factory, put
from beta.domain import TripNeeds
from beta.followup_schedule import finish_turn
from beta.followups import prepare_followup
from test_reference_prices import graph


START = datetime.fromisoformat('2026-12-17T10:00:00+08:00')
INVITE = dict(kind='contact_invitation', customer_message='方便加一下微信吗？我可以把资料整理给您。')


@pytest.fixture
def sessions(tmp_path):
    engine, make_session = factory('sqlite:///' + str(tmp_path / 'au-window.db'))
    Base.metadata.create_all(engine)
    yield make_session
    engine.dispose()


def begin(db, session, snapshot, text, at):
    guest = put(db, 'message', dict(role='user', content=text, occurred_at=at.isoformat()), owner=session.id)
    job = Job(kind='reception', owner=session.id, dedup_key=guest.id, status='running',
              payload={'revision': session.revision, 'message_id': guest.id})
    db.add(job)
    db.flush()
    return guest, job, CatalogExecutor(db, session, snapshot, session.revision, origin_job_id=job.id)


@contextmanager
def customer_price_request(sessions, mode):
    config = default_configuration('catalog')
    config['policy'].update(silence_evaluation_enabled=True, followup_reply_delay_minutes=5)
    config['modes']['au_chinese'] = dict(deepcopy(config['modes']['sales']),
                                         contact_followup_minutes=180)
    catalog = graph(kind='retail', reference_terms=None, valid_from='2027-01-01', valid_until='2027-12-31')
    snap = compile_catalog_release(config, catalog.model_dump(mode='json'), trial=True)
    with sessions() as db, frozen_business_time(START):
        release = put(db, 'release', snap)
        trip = put(db, 'trip', TripNeeds(customer_id='mock').model_dump(mode='json'))
        session = put(db, 'session', dict(release_id=release.id, trip_id=trip.id, mode=mode))
        guest, job, execute = begin(db, session, snap, '3位成人，无儿童，3月21日拼团多少钱？', START)
        saved = execute.execute('update_trip', dict(field='composition', source_id=guest.id,
            state='known', party_composition={'adults': 3, 'children': 0}, quote='3位成人，无儿童'), 'party')
        assert saved['status'] == 'success'
        fare = execute.execute('quote', dict(product_id='r', departure='2027-03-21', group_type='shared'), 'fare')
        assert fare['status'] == 'success' and fare['offers']
        yield db, job, session, execute, snap


def priced_turn(sessions, mode='au_chinese', schedule=None):
    with customer_price_request(sessions, mode) as (db, job, session, execute, snap):
        plan = execute.execute('schedule_followup', schedule, 'plan') if schedule else None
        card = execute.execute('present', dict(kind='quote', ids=['r'], quote_source_id='fare',
                                              display_language='zh'), 'card')
        assert card['status'] == 'success' and card['presentation_id'] and not card['delivery_confirmed']
        answer = execute.execute('present', dict(kind='consultation', customer_message='这份是三位的团费。'), 'answer')
        assert answer['status'] == 'success'
        job.status = 'completed'
        finish_turn(db, job, session, snap['config']['policy'], answer['message_id'])
        db.commit()
        task = db.scalar(select(Job).where(Job.kind=='followup', Job.owner==session.id, Job.status=='scheduled'))
        if task is None:
            return session.id, None, None, plan
        due = task.available_at.replace(tzinfo=timezone.utc)
        return session.id, task.id, int((due - START).total_seconds() / 60), plan


def at_due(sessions, sid, jid, minutes, *, allow):
    with frozen_business_time(START + timedelta(minutes=minutes)):
        with sessions() as db:
            job = db.get(Job, jid)
            assert job.owner == sid and job.status == 'scheduled'
            job.status = 'running'
            db.commit()
        assert prepare_followup(sessions, jid), 'The scheduled assessment must remain possible.'
        with sessions() as db:
            session = db.get(Record, sid)
            snap = db.get(Record, session.payload['release_id']).payload
            execute = CatalogExecutor(db, session, snap, session.revision, origin_job_id=jid)
            result = execute.execute('present', INVITE, 'invitation')
            receipts = list(db.scalars(select(Record).where(Record.owner==sid, Record.kind=='contact_invitation')))
            if allow:
                assert result['status']=='success' and len(receipts)==1
                assert not result['delivery_confirmed'] and receipts[0].payload['job_id']==jid
            else:
                assert result['status']=='not_applicable' and not receipts
                assert db.scalar(select(Record).where(Record.owner==sid, Record.kind=='message',
                    Record.payload['job_id'].as_string()==jid)) is None
                # Blocking only the unsolicited invitation must not block a useful reply.
                help_only = execute.execute('present', dict(kind='consultation',
                    customer_message='如果同行人数有变，我也可以帮您重新算一下。'), 'help')
                assert help_only['status']=='success' and not help_only['delivery_confirmed']


@pytest.mark.parametrize('mode', ['au_chinese', 'platform'])
def test_five_minute_value_task_cannot_become_an_early_invitation(sessions, mode):
    sid, jid, minutes, _ = priced_turn(sessions, mode)
    assert minutes == 5
    with sessions() as db:
        assert db.get(Job, jid).payload['purpose']=='value_followup'
    at_due(sessions, sid, jid, minutes, allow=False)


@pytest.mark.parametrize('mode, expected', [('au_chinese', 180), ('sales', 5)])
def test_permitted_contact_after_the_mode_specific_delay(sessions, mode, expected):
    sid, jid, minutes, plan = priced_turn(sessions, mode, dict(purpose='contact_invitation', timing='after_response'))
    assert plan['status']=='success' and minutes==expected
    at_due(sessions, sid, jid, minutes, allow=True)


def test_unsolicited_explicit_time_cannot_bypass_the_window(sessions):
    early = dict(purpose='contact_invitation', timing='explicit', due_at=(START + timedelta(minutes=3)).isoformat())
    sid, jid, minutes, plan = priced_turn(sessions, schedule=early)
    # Refusing the plan, delaying it or refusing the actual send are each safe.
    if plan['status']=='not_applicable' or jid is None:
        with sessions() as db:
            assert not list(db.scalars(select(Record).where(Record.owner==sid, Record.kind=='contact_invitation')))
        return
    assert plan['status']=='success'
    if minutes < 180:
        at_due(sessions, sid, jid, minutes, allow=False)


def test_guest_request_can_be_handled_immediately_after_pricing(sessions):
    sid, jid, _, _ = priced_turn(sessions)
    at = START + timedelta(minutes=1)
    with sessions() as db, frozen_business_time(at):
        session = db.get(Record, sid)
        session.revision += 1
        db.get(Job, jid).status = 'cancelled'
        snap = db.get(Record, session.payload['release_id']).payload
        guest, _, execute = begin(db, session, snap, '我想加微信，怎样给您？', at)
        preference = execute.execute('update_communication', dict(field='channel_preference',
            value='alternate_channel', source_id=guest.id, quote=guest.payload['content']), 'preference')
        assert preference['status']=='success'
        result = execute.execute('present', dict(kind='contact_invitation',
            customer_message='给我您常用的微信号或二维码就好。'), 'reply_to_request')
        assert result['status']=='success' and not result['delivery_confirmed']
        assert not session.payload.get('handoff')



@pytest.mark.parametrize('mode, permitted', [('au_chinese', False), ('sales', True), ('platform', False)])
def test_first_quote_cannot_smuggle_in_an_unsolicited_invitation(sessions, mode, permitted):
    # This guest only asked about a fare. The Australian Chinese mode explicitly
    # separates the fare from an unsolicited off-platform invitation.
    with customer_price_request(sessions, mode) as (db, _, session, execute, _):
        reply = dict(kind='reply', ids=['r'], quote_source_id='fare', display_language='zh')
        result = execute.execute('present', {**reply, 'invitation': INVITE['customer_message']}, 'combined')
        db.flush()
        rows = select(Record).where(Record.owner == session.id)
        invitations = list(db.scalars(rows.where(Record.kind == 'contact_invitation')))
        if permitted:
            assert result['status'] == 'success' and len(invitations) == 1
        else:
            assert result['status'] == 'not_applicable' and not invitations
            assert db.scalar(rows.where(Record.kind == 'presentation')) is None
            assert db.scalar(rows.where(Record.kind == 'message',
                                        Record.payload['role'].as_string() == 'assistant')) is None
            result = execute.execute('present', reply, 'fare_without_invitation')
            assert result['status'] == 'success' and not result.get('already_presented')
        assert len(list(db.scalars(rows.where(Record.kind == 'presentation')))) == 1


def test_lookup_only_does_not_start_the_180_minute_timer(sessions):
    with customer_price_request(sessions, 'au_chinese') as (db, job, session, execute, snap):
        from beta.communication import quote_contact_at
        assert quote_contact_at(session.payload, snap['config']) is None


def test_quote_receipt_time_survives_repeat_and_applies_to_later_ordinary_turn(sessions):
    from beta.communication import quote_contact_at
    with customer_price_request(sessions, 'au_chinese') as (db, job, session, execute, snap):
        args = dict(kind='quote', ids=['r'], quote_source_id='fare', display_language='zh')
        shown = execute.execute('present', args, 'original')
        assert shown['status'] == 'success'
        when = START + timedelta(minutes=180)
        assert quote_contact_at(session.payload, snap['config']) == when
        assert session.payload['latest_priced_display']['presentation_id'] == shown['presentation_id']
        with frozen_business_time(START + timedelta(minutes=15)):
            assert execute.execute('present', args, 'again')['already_presented']
            assert quote_contact_at(session.payload, snap['config']) == when
            session.revision += 1
            guest, _, next_action = begin(db, session, snap, '酒店怎么样？', START+timedelta(minutes=15))
            result = next_action.execute('present', INVITE, 'new_question')
            assert result['reason'] == 'quote_contact_delay'
            assert result['eligible_after'] == when.isoformat()
            result = next_action.execute('present',
                dict(kind='consultation', customer_message='您想看酒店的照片吗？'), 'hotel')
            assert result['turn_complete']


def test_stale_choice_does_not_allow_early_timed_invitation(sessions):
    with customer_price_request(sessions, 'au_chinese') as (db, job, session, execute, snap):
        earlier = put(db, 'message', dict(role='user', content='有微信吗？'), owner=session.id)
        execute.execute('update_communication', dict(field='channel_preference',value='alternate_channel',
            source_id=earlier.id,quote=earlier.payload['content']), 'preference')
        result = execute.execute('present', dict(kind='quote', ids=['r'],
                                  quote_source_id='fare',display_language='zh'), 'price')
        assert result['status'] == 'success'
        assert execute.execute('present', INVITE, 'not_this_message')['reason'] == 'quote_contact_delay'
