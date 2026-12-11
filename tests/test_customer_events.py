from beta.business_clock import frozen_business_time
from beta.customer_events import receive_customer
from beta.db import Job, Record, uid
from beta.followup_schedule import arrange
from beta.followups import prepare_followup
from test_followup_horizon import seeded, START


def test_new_message_replaces_old_followup_without_cancelling_replay_parent(tmp_path):
    sessions, old_id, sid = seeded(tmp_path)
    with frozen_business_time(START), sessions() as db:
        session = db.get(Record, sid)
        old = db.get(Job, old_id)
        old.status = 'evaluation_pending'
        parent = Job(kind='evaluation', status='running', owner=sid, dedup_key=uid())
        db.add(parent); db.flush()
        parent_id = parent.id
        receive_customer(db, session, 'We prefer a relaxed trip', START)
        db.flush()
        snapshot = db.get(Record, session.payload['release_id']).payload
        result = arrange(db, session, snapshot, {
            'purpose': 'value_followup', 'timing': 'explicit',
            'due_at': '2026-11-28T12:10:00+08:00',
        })
        assert result['status'] == 'success'
        assert old.status == 'cancelled'
        assert parent.status == 'running'
        latest_id = result['job_id']
        assert db.get(Job, latest_id).payload['revision'] == session.revision
        db.commit()
    with sessions() as db:
        db.get(Job, latest_id).status = 'running'; db.commit()
    with frozen_business_time('2026-11-28T12:10:00+08:00'):
        assert prepare_followup(sessions, latest_id)
    with sessions() as db:
        assert db.get(Job, parent_id).status == 'running'


def test_customer_event_preserves_human_control_and_consent(tmp_path):
    sessions, jid, sid = seeded(tmp_path)
    with sessions() as db:
        session = db.get(Record, sid)
        session.payload = {**session.payload, 'handoff': 'Advisor',
            'communication': {'proactive_permission': 'declined'},
            'advisor_followup': {'job_id': jid}, 'followup': {'job_id': jid}}
        db.commit()
        before = session.revision
        message = receive_customer(db, session, 'One more question', START)
        assert session.revision == before + 1
        assert session.payload['handoff'] == 'Advisor'
        assert session.payload['communication']['proactive_permission'] == 'declined'
        assert session.payload['advisor_followup'] is None
        assert session.payload['followup'] is None
        assert message.payload['revision'] == session.revision
        assert message.payload['occurred_at'] == START


def test_new_message_cancels_inflight_reply_but_keeps_completed_history(tmp_path):
    sessions, jid, sid = seeded(tmp_path)
    with sessions() as db:
        completed = Job(kind='reception', status='completed', owner=sid, dedup_key=uid())
        inflight = Job(kind='evaluation_turn', status='running', owner=sid, dedup_key=uid())
        unrelated = Job(kind='followup', status='scheduled', owner='another-session', dedup_key=uid())
        db.add_all([completed, inflight, unrelated]); db.flush()
        receive_customer(db, db.get(Record, sid), 'Actually change the date', START)
        assert inflight.status == 'cancelled'
        assert inflight.result['reason'] == 'customer_superseded'
        assert completed.status == 'completed' and unrelated.status == 'scheduled'
