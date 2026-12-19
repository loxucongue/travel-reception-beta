"""Exercise customer progress through real writes and the next-turn model projection."""
from copy import deepcopy

import pytest
from sqlalchemy import select

from beta.advisor_context import conversation_focus, guest_focus
from beta.catalog_release import compile_catalog_release
from beta.consultation import focus_questions
from beta.db import Record, put
from test_advisor_delivery import agent, messages
from test_advisor_execution_receipts import env
from test_guided_delivery import fixture_data


def guest(db, text):
    return put(db, 'message', dict(role='user', content=text), owner='s')


def record_concern(executor, event, call_id, **kwargs):
    return executor.execute('update_trip', dict(
        field='concerns', topic='requirements', concern_product='route',
        state='known', value=event.payload['content'], quote=event.payload['content'],
        source_id=event.id, **kwargs), call_id)


def projected(db):
    trip = deepcopy(db.get(Record, 't').payload)
    focus_questions(trip, 's')
    return trip


@pytest.mark.parametrize('remaining,expected', [('', 'answered'), ('Confirm the boundary', 'partial')])
def test_condition_reply_and_later_price_question_do_not_confirm_customer_facts(env, remaining, expected):
    cfg, graph = fixture_data()
    cfg['delivery_choices']['answers']['terms']['fields_only'] = True
    snap = compile_catalog_release(cfg, graph, trial=True)
    with env[0]() as db:
        db.get(Record, 'r').payload = snap
        executor = agent(db, snap)
        limit = guest(db, 'No older than 75.')
        assert record_concern(executor, limit, 'record')['status'] == 'success'
        args = dict(kind='reply', ids=['route'], display_language='en',
                    reply_fields=['answer.terms', 'answer.document'],
                    answer_to='requirements', remaining=remaining)
        blocked = executor.execute('present', dict(args, related_advice='You qualify.'), 'unsafe')
        assert blocked['reason'] == 'reviewed_fields_only'
        assert not messages(db)
        assert projected(db)['pending_questions'][0]['status'] == 'open'
        result = executor.execute('present', args, 'terms')
        assert result['status'] == 'success'
        reply, = messages(db)
        assert reply.payload['asked_for'] == ['travel_document_type']
        guest(db, 'And how much would it cost?')
        db.commit()

    with env[0]() as db:
        trip = projected(db)
        question, = trip['pending_questions']
        assert question['status'] == expected and question['remaining'] == remaining
        assert question['answer_id'] == result['message_id'] and not question['feedback_id']
        assert trip['concerns']['requirements']['value'] == 'No older than 75.'
        assert trip['composition']['state'] == 'unknown'
        history = list(db.scalars(select(Record).where(
            Record.kind == 'message', Record.owner == 's').order_by(Record.created_at)))
        focus = conversation_focus(history)
        asked = focus['progress']['already_asked']['travel_document_type']
        assert asked['later_guest_messages'] == 1 and 'confirmed' not in asked
        view = guest_focus(dict(trip=trip, conversation_focus=focus), snap['config'], 'sales')
        concern, = view['concerns_to_review']
        assert concern['status'] == expected and concern['quote'] == 'No older than 75.'


def test_resolution_needs_later_guest_evidence_and_does_not_assign_a_document(env):
    snap = compile_catalog_release(*fixture_data(), trial=True)
    with env[0]() as db:
        db.get(Record, 'r').payload = snap
        executor = agent(db, snap)
        limit = guest(db, 'What are the conditions?')
        record_concern(executor, limit, 'record')
        result = executor.execute('present', dict(kind='reply', ids=['route'],
            display_language='en', reply_fields=['answer.terms'], answer_to='requirements'), 'answer')
        assert result['status'] == 'success'
        with pytest.raises(ValueError):
            record_concern(executor, limit, 'invalid_feedback', feedback='resolved')
        assert projected(db)['pending_questions'][0]['status'] == 'answered'
        feedback = guest(db, 'That clears it up.')
        assert record_concern(executor, feedback, 'feedback', feedback='resolved')['status'] == 'success'
        assert not projected(db)['pending_questions']
        trip = db.get(Record, 't').payload
        question, = trip['pending_questions']
        assert question['status'] == 'resolved' and question['feedback_id'] == feedback.id
        assert trip['composition']['state'] == 'unknown'
