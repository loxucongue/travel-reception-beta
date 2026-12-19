"""A silent period has one copy of each approved question, across jobs and languages."""

import pytest
from beta.advisor_delivery import visible_contracts
from beta.advisor_service import outreach_menu
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.db import Job, Record, put
from beta.turn_brief import decode_action, tool_menu
from test_advisor_delivery import messages
from test_advisor_execution_receipts import env
from test_advisor_service import trial


@pytest.fixture
def desk(env):
    base = trial()
    config = base['config']
    choices = config['delivery_choices']
    choices.update(reviewed_service_actions=True, reviewed_photos_only=True)
    choices['short_replies'].update(
        together=dict(topic='composition', text=dict(zh_hans='和谁同行？', zh_hant='和誰同行？', en='With whom?')),
        ages=dict(topic='composition', text=dict(zh_hans='有小朋友吗？', zh_hant='有小朋友嗎？', en='Any children?')))
    snap = compile_catalog_release(config, base['catalog'], trial=True)
    with env[0]() as db:
        db.get(Record, 'r').payload = snap
        db.commit()
    return env[0], snap


def ask(db, snap, job_id, choice='party', locale='en', timer=True):
    cfg = snap['config']
    session = db.get(Record, 's')
    wire = tool_menu(visible_contracts(release_tool_contracts(snap), cfg, 'sales', {}), cfg, {})
    if timer:
        wire = outreach_menu(wire, cfg)
    job = Job(id=job_id, kind='followup' if timer else 'reply', owner='s', status='running',
              dedup_key=job_id, payload=dict(revision=session.revision, purpose='value_followup' if timer else ''))
    db.add(job)
    db.flush()
    name, args, error = decode_action('quick_reply', dict(choice=choice, locale=locale), wire, cfg)
    assert error is None
    return CatalogExecutor(db, session, snap, session.revision, job_id).execute(name, args, job_id + '-tool')


@pytest.mark.parametrize('first_timer', [True, False])
def test_restart_and_translation_cannot_repeat_a_committed_question(desk, first_timer):
    sessions, snap = desk
    with sessions() as db:
        assert ask(db, snap, 'first', timer=first_timer)['message_id']
        put(db, 'message', dict(role='assistant', content='Another useful note'), owner='s')
        db.commit()
    with sessions() as db:
        for i, locale in enumerate(('en', 'zh_hant', 'zh_hans')):
            blocked = ask(db, snap, f'again{i}', locale=locale)
            assert blocked['already_presented'] and blocked['reason'] == 'same_question_since_guest'
            assert not blocked['turn_complete'] and not blocked['displayed'] and not blocked.get('message_id')
        assert len(messages(db)) == 2
        put(db, 'message', dict(role='user', content='Can you ask that again?'), owner='s')
        assert ask(db, snap, 'next')['message_id']
        assert len(messages(db)) == 3


def test_distinct_questions_with_the_same_topic_stay_available(desk):
    sessions, snap = desk
    with sessions() as db:
        assert ask(db, snap, 'one', 'together')['message_id']
        assert ask(db, snap, 'two', 'ages')['message_id']
        assert ask(db, snap, 'three', 'together')['already_presented']
        assert len(messages(db)) == 2


def test_other_session_or_draft_does_not_count_and_interactive_dialogue_is_unrestricted(desk):
    sessions, snap = desk
    with sessions() as db:
        put(db, 'message', dict(role='assistant', content='How many?'), owner='other')
        put(db, 'progress', dict(role='assistant', content='How many?'), owner='s')
        assert ask(db, snap, 'one')['message_id']
        assert ask(db, snap, 'two', timer=False)['message_id']
        assert len(messages(db)) == 2
