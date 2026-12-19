"""Runtime contracts for one unpriced request and unrelated guest questions."""
import asyncio
import json

import pytest
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.turn_brief import single_gap
from test_advisor_execution_receipts import env
from test_advisor_delivery import messages
from test_guided_delivery import records
from test_service_decisions import candidate


GAP = dict(product_id='route', group_type='shared', departure='2027-01-06')
PRICED = dict(GAP, departure='2027-04-02')


def invoke(env, steps):
    sessions, _ = env
    with sessions.begin() as db:
        db.get(Record, 'r').payload = candidate()
        db.get(Record, 'u').payload = dict(role='user', content='3 people. How much? Can I connect?')

    class Replay:
        def __init__(self, _):
            self.i = 0

        async def stream(self, system, history, tools, *args, **kwargs):
            self.i += 1
            last = json.loads(history[-1]['content']) if self.i > 1 else {}
            last = last.get('data', last)
            menu = {t['function']['name']:t['function']['parameters']['properties'] for t in tools}
            for j, (name, arg) in enumerate(steps(self.i, system, last, menu)):
                yield dict(type='tool', name=name, id=f'c{self.i}_{j}', arguments=json.dumps(arg))

    with frozen_business_time('2026-12-02T20:00:00+08:00'):
        asyncio.run(reception(sessions, 'j', Replay))
    with sessions() as db:
        assert db.get(Job, 'j').status == 'completed'
        assert not records(db, 'contact_invitation')
        assert not records(db, 'deliverable')
        return [r.payload for r in records(db, 'presentation')], [m.payload for m in messages(db)]


def missing(view, tools, system):
    assert view['quote_kind'] == 'unpriced' and not view.get('party_comparison')
    assert view['gap_reply'] == single_gap(view)
    assert 'fare_gap_reply' in system and 'comparison_to_present' not in system
    assert not {'asked_for', 'follow_up'} & tools['present'].keys()
    assert {'reply_fields', 'related_advice'} <= tools['present'].keys()
    assert 'asked_for' in tools['consult_guest']
    option = view['current_consultation']['mixed_question_option']
    assert option['price_card'] == {**view['gap_reply'], 'kind':'quote'}
    return view['gap_reply'], option['price_card']


@pytest.mark.parametrize('way', ['direct', 'combined', 'separate', 'retry'])
def test_single_gap_reply_choices_and_unsupported_extra_question(env, way):
    advice = 'Allow time for your transfer.'
    question = 'What time does your flight arrive?'
    closed = {}

    def steps(i, system, view, tools):
        if i == 1:
            yield 'quote', GAP
        elif i == 2:
            reply, card = missing(view, tools, system)
            closed.update(reply, display_language='en')
            if way == 'combined':
                yield 'present', dict(closed, related_advice=advice)
            elif way == 'separate':
                yield 'present', dict(card, display_language='en')
            elif way == 'retry':
                # Even a model ignoring the menu must not cause partial delivery.
                yield 'present', dict(closed, follow_up=question, asked_for=['dates'])
            else:
                yield 'present', closed
        else:
            assert i == 3
            if way == 'retry':
                assert view['reason'] == 'unpriced_question_outside_receipt'
                assert 'follow_up' not in tools['present']
                yield 'present', closed
            else:
                assert way == 'separate'
                assert view['kind'] == 'quote' and view['presentation_id']
                assert 'follow_up' in tools['present'] and 'fare_gap_reply' not in system
                yield 'consult_guest', dict(customer_message=question, display_language='en', asked_for=['dates'])

    cards, replies = invoke(env, steps)
    assert len(cards) == len(replies) == 1
    assert cards[0]['quotation']['quote_kind'] == 'unpriced'
    assert (advice in replies[0]['content']) == (way == 'combined')
    assert (replies[0]['content'] == question) == (way == 'separate')
    with env[0]() as db:
        assert 'latest_priced_display' not in db.get(Record, 's').payload


@pytest.mark.parametrize('order', ['price', 'gap_then_price', 'both', 'price_then_gap'])
def test_normal_price_and_mixed_quote_batch_keep_valid_fields(env, order):
    def steps(i, system, view, tools):
        if i == 1:
            if order == 'both':
                yield 'quote', GAP
            if order == 'gap_then_price':
                yield 'quote', GAP
            else:
                yield 'quote', PRICED
                if order == 'price_then_gap':
                    yield 'quote', GAP
        elif i == 2 and order == 'gap_then_price':
            missing(view, tools, system)
            yield 'quote', PRICED
        else:
            assert i == 2 + int(order == 'gap_then_price')
            assert 'fare_gap_reply' not in system
            assert {'follow_up', 'asked_for', 'related_advice'} <= tools['present'].keys()
            if order == 'price_then_gap':
                assert view['quote_kind'] == 'unpriced'
                yield 'present', dict(view['gap_reply'], display_language='en')
            else:
                assert view['quote_kind'] != 'unpriced'
                yield 'present', dict(view['presentation_arguments'], display_language='en')

    cards, replies = invoke(env, steps)
    assert len(cards) == len(replies) == 1
    assert (cards[0]['quotation']['quote_kind'] == 'unpriced') == (order == 'price_then_gap')


def test_changed_need_requires_new_lookup_but_old_receipt_still_rejected(env):
    old = {}

    def steps(i, system, view, tools):
        if i == 1:
            yield 'quote', GAP
        elif i == 2:
            old.update(missing(view, tools, system)[0], display_language='en')
            yield 'update_trip', dict(field='party_size', state='known', source_id='u', quote='3 people', value=3)
        elif i == 3:
            assert 'fare_update' in system and 'fare_gap_reply' not in system
            yield 'present', old
        elif i == 4:
            assert view['reason'] == 'quote_context_changed'
            yield 'quote', GAP
        else:
            assert i == 5 and 'fare_update' not in system
            corrected, _ = missing(view, tools, system)
            assert corrected['quote_source_id'] != old['quote_source_id']
            yield 'present', dict(corrected, display_language='en')

    cards, replies = invoke(env, steps)
    assert len(cards) == len(replies) == 1
    assert cards[0]['quote_source_id'] != old['quote_source_id']
