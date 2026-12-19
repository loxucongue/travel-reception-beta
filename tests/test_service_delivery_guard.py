"""Exercise service-group receipts in the real runtime with a local scripted provider."""
import asyncio
import json

import pytest

from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import reception
from beta.db import Job, Record, put
from test_advisor_execution_receipts import env
from test_advisor_delivery import messages
from test_guided_delivery import records
from test_service_groups import draft


DETAIL = dict(product_id='r', section='service_example', display_language='en', more_questions=True)


def run_batch(env, batch):
    sessions, _ = env
    cfg, graph = draft()
    cfg['delivery_choices']['single_delivery'] = True
    with sessions.begin() as db:
        db.get(Record, 'r').payload = compile_catalog_release(cfg, graph, trial=True)
    rounds = []

    class Script:
        def __init__(self, _):
            pass

        async def stream(self, system, history, tools, *args, **kwargs):
            rounds.append(history)
            if len(rounds) == 1:
                for i, (name, body) in enumerate(batch):
                    yield dict(type='tool', name=name, id=f't{i}',
                               arguments=body if isinstance(body, str) else json.dumps(body))
            else:
                assert len(rounds) == 2
                yield dict(type='tool', name='consult_guest', id='retry',
                           arguments=json.dumps({'customer_message':'Revised after checking the receipt.'}))

    asyncio.run(reception(sessions, 'j', Script))
    with sessions() as db:
        assert db.get(Job,'j').status == 'completed'
        replies = [m.payload['content'] for m in messages(db)]
        outcomes = [t.payload['result'] for t in records(db, 'tool')]
        return rounds, replies, outcomes, len(records(db, 'presentation'))


@pytest.mark.parametrize('failed', [
    '{',
    dict(DETAIL, extra=True),
    dict(DETAIL, product_id='route'),
    dict(DETAIL, display_language='zh', chinese_script='Hans'),
])
def test_failed_service_group_requires_a_new_decision_before_sending(env, failed):
    rounds, replies, outcomes, cards = run_batch(env, [
        ('show_detail', failed),
        ('consult_guest', {'customer_message':'I sent both photos above.'})
    ])
    assert cards == 0
    assert replies == ['Revised after checking the receipt.']
    assert len(rounds) == 2
    assert any(o.get('reason') == 'review_failed_display' for o in outcomes)
    assert 'review_failed_display' in rounds[1][-1]['content']


@pytest.mark.parametrize('later', [
    ('show_detail', DETAIL),
    ('show_introduction', {'ids':['r'], 'display_language':'zh'}),
])
def test_later_success_does_not_erase_a_failed_display_in_the_same_batch(env, later):
    rounds, replies, outcomes, cards = run_batch(env, [
        ('show_detail', dict(DETAIL, product_id='route')),
        later,
        ('quick_reply', {'choice':'party', 'locale':'en'})
    ])
    assert cards == 1
    assert replies == ['Revised after checking the receipt.']
    assert len(rounds) == 2
    assert any(o.get('reason') == 'review_failed_display' for o in outcomes)


@pytest.mark.parametrize('closing', [
    ('wait', dict(reason='pause', acknowledgement=dict(language='en', text='Enjoy the photos.'))),
    ('handoff', dict(reason='request', basis='customer_transfer', source_id='u',
                     quote='4月15至20日出发', customer_message='See the pictures above.')),
])
def test_failed_group_also_defers_a_message_bundled_with_a_closing_action(env, closing):
    _, replies, outcomes, cards = run_batch(env, [
        ('show_detail', dict(DETAIL, section='missing')),
        closing
    ])
    assert cards == 0 and replies == ['Revised after checking the receipt.']
    assert any(o.get('reason') == 'review_failed_display' for o in outcomes)


def test_silent_wait_remains_available_after_an_unsuccessful_display(env):
    with env[0].begin() as db:
        put(db, 'message', dict(role='assistant', content='Earlier answer.'), owner='s', id='answered')
        put(db, 'message', dict(role='user', content='Thanks!'), owner='s')
    rounds, replies, outcomes, cards = run_batch(env, [
        ('show_detail', dict(DETAIL, section='missing')),
        ('wait', dict(reason='No other contribution', close_after_reply_id='answered'))
    ])
    assert cards == 0 and replies == ['Earlier answer.'] and len(rounds) == 1
    assert all(o.get('reason') != 'review_failed_display' for o in outcomes)


def test_successful_service_group_can_still_share_a_batch_with_an_answer(env):
    rounds, replies, outcomes, cards = run_batch(env, [
        ('show_detail', DETAIL),
        ('consult_guest', {'customer_message':'Here is the answer to your separate question.'})
    ])
    assert cards == 1
    assert replies == ['Here is the answer to your separate question.']
    assert len(rounds) == 1 and all(o['status'] == 'success' for o in outcomes)
