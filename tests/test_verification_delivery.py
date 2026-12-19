"""Guest evidence, reviewed fields, pricing and local desk registration on one reply."""
import asyncio
from copy import deepcopy
import json

import pytest
from pydantic import ValidationError

from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.consultation import work_context
from beta.consultation_delivery import actual_checks
from beta.db import Job, Record, put
from beta.turn_brief import decode_action
from test_advisor_execution_receipts import env
from test_single_delivery import agent, menu, messages, records, trial, wire


QUESTION = 'Does it include flights and accommodation?'
CHECK = dict(source_id='u', quote=QUESTION, topic='inclusions')
ADVICE = dict(ids=['route'], display_language='en', customer_message='Flights are still unconfirmed.')


def setup(db, snap, content=QUESTION):
    db.get(Job, 'j').kind = 'reception'
    db.get(Record, 'r').payload = snap
    db.get(Record, 'u').payload = dict(role='user', content=content)
    db.flush()
    return agent(db, snap)


def test_only_selected_actions_can_request_a_check():
    def offered(snap, **ctx):
        return {t['function']['name'] for t in menu(snap, **ctx)
                if 'verification' in t['function']['parameters']['properties']}
    assert not offered(trial(False))
    snap = trial()
    assert offered(snap) == {'consult_guest', 'present'}
    assert not offered(snap, conversation_focus={'progress':{'trigger':'scheduled_review'}})
    assert not offered(snap, human_control={'owner':'advisor'})
    with pytest.raises(ValidationError):
        from beta.advisor_delivery import SinglePresent
        SinglePresent.model_validate(dict(kind='consultation', **ADVICE,
                                          verification=dict(CHECK, status='checking')))


def test_missing_facts_or_a_conditional_offer_do_not_create_tasks(env):
    snap = trial()
    with env[0].begin() as db:
        e = setup(db, snap)
        assert e.execute('present', wire(snap, dict(ADVICE, verification=None)), 'out')['status'] == 'success'
        assert not records(db, 'deliverable')
        assert messages(db)[0].payload['content'] == ADVICE['customer_message']


def test_only_one_route_requires_a_choice_on_the_advisor_wire():
    snap = trial()
    offered = menu(snap)
    schemas = {t['function']['name']:t['function']['parameters'] for t in offered}
    free = schemas['consult_guest']
    assert 'verification' not in free['required']
    assert free['if']['required'] == ['ids']
    assert free['if']['properties']['ids'] == {'minItems':1, 'maxItems':1}
    assert free['then'] == {'required':['verification']}
    assert {v['type'] for v in free['properties']['verification']['anyOf']} == {'object','null'}
    assert 'then' not in schemas['present'] and 'verification' not in schemas['quick_reply']['properties']
    def decision(args):
        return decode_action('consult_guest', args, offered, snap['config'])[2]
    assert decision(ADVICE)['reason'] == 'verification_choice_required'
    assert decision(dict(ADVICE, verification='null'))['reason'] == 'invalid_verification_choice'
    assert decision(dict(ADVICE, ids=['route','route']))['reason'] == 'verification_duplicate_routes'
    assert not decision(dict(ADVICE, verification=None)) and not decision(dict(ADVICE, verification=CHECK))
    assert not decision(dict(ADVICE, ids=['route','other']))
    assert not decision(dict(customer_message='Sounds good.'))
    assert wire(trial(False), ADVICE)['kind'] == 'consultation'
    assert wire(snap, ADVICE, conversation_focus={'progress':{'trigger':'scheduled_review'}})


@pytest.mark.parametrize('kind',['reception','evaluation_turn'])
def test_missing_choice_is_recoverable_before_any_message_or_task(env,kind):
    sessions, _ = env
    snap = trial()
    with sessions.begin() as db:
        setup(db, snap)
        db.get(Job, 'j').kind=kind
    rounds = []

    class Script:
        def __init__(self, _):
            pass

        async def stream(self, system, history, tools, *args, **kwargs):
            rounds.append(history)
            if len(rounds) == 1:
                body = dict(ADVICE, customer_message='I will ask about the hotel and get back to you.')
            else:
                assert len(rounds) == 2
                assert 'verification_choice_required' in history[-1]['content']
                with sessions() as db:
                    assert not messages(db) and not records(db, 'deliverable')
                body = dict(ADVICE, verification=CHECK)
            yield dict(type='tool', name='consult_guest', id='t'+str(len(rounds)), arguments=json.dumps(body))

    asyncio.run(reception(sessions, 'j', Script))
    with sessions() as db:
        assert len(rounds) == 2 and db.get(Job,'j').status == 'completed'
        msg, = messages(db)
        task, = records(db, 'deliverable')
        assert msg.payload['content'] == ADVICE['customer_message']+'\n'+msg.payload['work_receipt']['excerpt']
        assert msg.payload['work_receipt']['task_id'] == task.id


@pytest.mark.parametrize('reuse', [False, True])
def test_one_check_bound_to_an_actual_question_and_reply_across_restart(env, reuse):
    snap = trial()
    args = wire(snap, dict(ADVICE, verification=CHECK))
    with env[0].begin() as db:
        e = setup(db, snap)
        put(db, 'message', dict(role='user', content='Five days, please.'), owner='s')
        if reuse:
            before = e.execute('update_trip', dict(field='concerns', state='known', **CHECK,
                               concern_product='route', request_review=True), 'request')
        result = e.execute('present', args, 'out')
        assert result['status'] == 'success' and result['turn_complete']
        if reuse:
            assert before['desk_request']['task_id'] == result['work_receipt']['task_id']
    with env[0].begin() as db:
        e = agent(db, snap)
        assert e.execute('present', args, 'out') == result
        assert e.execute('present', args, 'duplicate')['status'] == 'not_applicable'
        msg, = messages(db)
        task, = records(db, 'deliverable')
        receipt = result['work_receipt']
        assert msg.payload['work_receipt'] == receipt
        assert msg.payload['content'] == ADVICE['customer_message']+'\n'+receipt['excerpt']
        assert receipt['task_id'] == task.id and receipt['stage'] == 'pending'
        assert receipt['desk_event'] is None and task.payload['acknowledgement_id'] == msg.id
        assert task.payload['source_id'] == 'u' and task.payload['excerpt'] == QUESTION
        assert task.payload['rehearsal_only'] and task.payload['product_id'] == 'route'
        session = db.get(Record, 's')
        assert not session.payload.get('handoff') and not records(db, 'contact_invitation')
        assert not actual_checks(work_context(db, session))['checking_now']


@pytest.mark.parametrize('locale', ['Hans', 'Hant'])
def test_reviewed_tip_answer_keeps_unconfirmed_terms_and_optional_receipt(env, locale):
    snap = trial()
    with env[0].begin() as db:
        e = setup(db, snap, '小費怎麽算？')
        args = dict(kind='reply', ids=['route'], display_language='zh', chinese_script=locale,
                    reply_fields=['tip'], verification=dict(source_id='u', topic='tip', quote='小費怎麽算？'))
        assert e.execute('present', dict(args, related_advice='I will call you.'), 'bad')['status'] != 'success'
        assert not records(db, 'deliverable') and not messages(db)
        result = e.execute('present', wire(snap, args, tool='present'), 'reply')
        assert result['work_receipt']['stage'] == 'pending'
        msg, = messages(db)
        assert msg.payload['source_receipt']['fields']['tip']['amount_due'] is None
        assert msg.payload['content'].endswith(result['work_receipt']['excerpt'])
        assert msg.payload['reply_locale'] == 'zh_'+locale.lower()


def test_quote_gap_is_a_separate_choice_and_never_registers_after_failed_delivery(env):
    snap = trial()
    with frozen_business_time('2027-02-15T12:00:00+08:00'), env[0].begin() as db:
        e = setup(db, snap, 'Private price for five?')
        e.execute('update_trip', dict(field='party_size', state='known', source_id='u',
                                      quote='Private price for five?', value=5), 'size')
        quote = e.execute('quote', dict(product_id='route', group_type='private', party_size=5), 'price')
        assert quote.get('quote_kind') == 'unpriced', quote
        assert not records(db, 'deliverable')
        args = dict(kind='reply', ids=['route'], display_language='en', quote_source_id='price',
                    verification=dict(source_id='u', topic='fare', quote='Private price for five?'))
        assert e.execute('present', dict(args, quote_source_id='missing'), 'bad')['status'] != 'success'
        assert not messages(db) and not records(db, 'presentation') and not records(db, 'deliverable')
        result = e.execute('present', args, 'ok')
        assert result['work_receipt']['stage'] == 'pending'
        msg, = messages(db)
        card, = records(db, 'presentation')
        assert msg.payload['source_receipt']['presentation_id'] == card.id


@pytest.mark.parametrize('failure', ['other_session', 'quote', 'image', 'prior_turn', 'release', 'time',
                                     'cancelled', 'handoff', 'permission', 'invitation', 'scope', 'bad_fields'])
def test_rejection_has_no_combined_side_effects(env, failure):
    snap = trial()
    args = wire(snap, dict(ADVICE, verification=deepcopy(CHECK)))
    with env[0].begin() as db:
        e = setup(db, snap)
        if failure == 'other_session':
            db.get(Record, 'u').owner = 'other'
        elif failure == 'quote':
            args['verification']['quote'] = 'Invented'
        elif failure == 'image':
            db.get(Record, 'u').payload = dict(role='user', content=QUESTION, guest_image=True)
        elif failure == 'prior_turn':
            put(db, 'message', dict(role='assistant', content='Earlier'), owner='s')
            put(db, 'message', dict(role='user', content='New topic.'), owner='s')
        elif failure == 'release':
            db.get(Record, 'r').payload = dict(snap, digest='another release')
        elif failure == 'time':
            db.get(Job, 'j').kind = 'followup'
        elif failure == 'cancelled':
            db.get(Job, 'j').status = 'cancelled'
        elif failure == 'handoff':
            session = db.get(Record, 's')
            session.payload = {**session.payload, 'handoff':'owner'}
        elif failure == 'permission':
            snap['config']['tools'].remove('update_trip')
        elif failure == 'invitation':
            args.update(invitation='line', contact_excerpt='Flights')
        elif failure == 'scope':
            e.execute('update_trip', dict(field='concerns', state='known', **CHECK,
                                          concern_product='other'), 'question')
        else:
            args = dict(kind='reply', ids=['route'], display_language='en', reply_fields=['included'],
                        verification=CHECK)
        db.flush()
        previous = len(messages(db))
        assert e.execute('present', args, 'failed')['status'] != 'success'
        assert len(messages(db)) == previous
        assert not records(db, 'deliverable') and not records(db, 'contact_invitation')


def test_outer_transaction_rollback_discards_reply_and_registration(env):
    snap = trial()
    with env[0].begin() as db:
        setup(db, snap)
    with env[0]() as db:
        result = agent(db, snap).execute('present', wire(snap, dict(ADVICE, verification=CHECK)), 'out')
        assert result['status'] == 'success'
        db.rollback()
    with env[0]() as db:
        assert not messages(db) and not records(db, 'deliverable') and not db.get(Record, 'out')
