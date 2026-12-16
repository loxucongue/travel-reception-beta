"""Behavioral checks with synthetic guest/desk data. No remote model calls."""
import asyncio
import json

from sqlalchemy import select
import pytest

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception, system_context
from beta.consultation import prior_display, work_context
from beta.db import Job, Record, put
from beta.followup_context import displayed_media, review_exchange
from beta.followups import prepare_followup
from beta.worker import _run_job
from test_followup import setup
from test_followup_horizon import seeded
from test_introduction import bilingual


def album():
    data = bilingual()
    for mid, key in [('room', 'c'), ('room-copy', 'c'), ('lake', 'd')]:
        data['materials'].append({**data['materials'][0], 'id':mid, 'caption':mid,
                                  'sha256':key*64, 'blob_path':'blobs/'+key*64})
        data['entities'][0]['material_ids'].append(mid)
    return compile_catalog_release(default_configuration('catalog'), data, trial=True)


def test_historical_photo_stays_seen_past_recent_window_without_sending_old_ids(tmp_path):
    sessions, job_id, sid = setup(tmp_path)
    with sessions() as db:
        session = db.get(Record, sid)
        rid = session.payload['release_id']
        snapshot = album()
        db.get(Record, rid).payload = snapshot
        def card(mid, owner=sid, release=rid):
            put(db, 'presentation', dict(kind='recommendation', release_id=release,
                                          cards=[dict(id='r', material_ids=[mid])]), owner=owner)
        card('room')
        card('lake', owner='other')
        card('lake', release='retired')
        for i in range(13):
            card('map')
        state = work_context(db, session)
        assert len(state['recent_visible_topics']) == 12
        seen = displayed_media(db, session)
        assert seen == {'map', 'room'}
        state.update(active_release_id=rid, _displayed_media=seen,
            conversation_focus={'progress': {'trigger':'scheduled_review'}},
            last_text_discussion={'release_id':rid, 'ids':['r'], 'message_id':'earlier'},
            recorded_introductions=[dict(product_id='r', release_id=rid, complete=True)])
        _, view = system_context(snapshot, 'sales', state)
        assert '_displayed_media' not in view
        json.dumps(view)
        product = view['current_product_evidence']['products'][0]
        assert [p['id'] for p in product['additional_pictures']['options']] == ['lake']
        timer = CatalogExecutor(db, session, snapshot, session.revision, job_id)
        proposal = dict(kind='recommendation', ids=['r'], material_ids=['room-copy'])
        assert timer.execute('present', proposal, 'duplicate')['already_presented']
        assert not prior_display(db, session, dict(cards=[
            dict(id='other', material_ids=['room-copy'])]))
        assert not prior_display(db, session, dict(cards=[
            dict(id='r', material_ids=['room-copy'], details={'duration_days':{}})]))
        assert timer.execute('present', {**proposal,'material_ids':['lake']}, 'new')['presentation_id']
        direct = CatalogExecutor(db, session, snapshot, session.revision)
        assert direct.execute('present', proposal, 'guest-request')['presentation_id']


def test_partial_display_does_not_mark_the_whole_package_as_seen(tmp_path):
    sessions, jid, sid = setup(tmp_path)
    with sessions() as db:
        session = db.get(Record, sid)
        rid = session.payload['release_id']
        db.get(Record, rid).payload = album()
        put(db, 'presentation', dict(kind='introduction', release_id=rid, product_id='r',
            complete=False, items=[{'material_id':'map'}]), owner=sid)
        assert displayed_media(db, session) == {'map'}
        assert not prior_display(db, session, dict(cards=[dict(id='r', material_ids=['lake'])]))


def test_timed_decision_links_prior_replies_without_repeating_advisor_claims(tmp_path):
    sessions, jid, sid = setup(tmp_path)
    with sessions() as db:
        source = db.scalar(select(Record).where(Record.kind=='message', Record.owner==sid))
        earlier = put(db, 'message', dict(role='assistant', content='Earlier option', job_id='old'), owner=sid)
        db.add(Job(id='old', kind='followup', owner=sid, dedup_key='old', status='completed',
                   result={'message_id':earlier.id}))
        guest = put(db, 'message', dict(role='user',content='Can we skip the longer leg?'), owner=sid)
        reply = put(db, 'message', dict(role='assistant',actor='advisor',content='Old private desk wording'), owner=sid)
        trip = db.get(Record, db.get(Record, sid).payload['trip_id'])
        trip.payload = {**trip.payload,'pending_questions':[dict(session_id=sid, source_id=guest.id,
            quote=guest.payload['content'], status='answered', topic='route', answer_id=reply.id)]}
        db.get(Job, jid).payload = dict(revision=1, purpose='value_followup')
        db.commit()

    class Review:
        def __init__(self, _): pass
        async def stream(self, system, messages, *_):
            event = json.loads(messages[-1]['content'])
            assert event['history_positions'] == {
                'latest_guest':3, 'latest_reply':4, 'previous_timed_replies':[2],
                'advisor_since_guest':[4], 'recorded_answer_links':[{'guest':3, 'reply':4}]}
            assert 'Old private desk wording' not in system + messages[-1]['content']
            assert source.payload['content'] not in messages[-1]['content']
            yield {'type':'tool','id':'wait','name':'wait',
                   'arguments':json.dumps({'reason':'No additional verified difference.'})}

    asyncio.run(reception(sessions, jid, Review))
    with sessions() as db:
        assert db.get(Job, jid).result['action']=='wait'
        assert db.get(Record, sid).payload['followup']['status']=='waiting'
        assert len(list(db.scalars(select(Record).where(Record.kind=='message'))))==4


def test_rebased_history_cannot_turn_a_wait_or_an_unrelated_job_into_an_outreach(tmp_path):
    sessions, jid, sid = setup(tmp_path)
    with sessions() as db:
        session = db.get(Record, sid)
        history = [put(db, 'message', dict(role='user', content='Ask'), owner=sid) for _ in range(42)]
        guest = history[-1]
        for name, owner in [('other-job','other'), ('wait',sid), ('valid',sid)]:
            reply = put(db, 'message', dict(role='assistant', content='Reply', job_id=name), owner=sid)
            history.append(reply)
            db.add(Job(id=name, kind='followup', owner=owner, dedup_key=name, status='completed',
                       result={'action':'wait'} if name=='wait' else {'message_id':reply.id}))
        questions = [dict(session_id=sid, source_id=guest.id, answer_id=reply.id, status='withdrawn'),
                     dict(session_id='other', source_id=guest.id, answer_id=reply.id, status='answered')]
        assert review_exchange(db, session, history, questions)=={
            'latest_guest':37, 'latest_reply':40, 'previous_timed_replies':[40]}


@pytest.mark.parametrize('ending', ['wait', 'caption', 'interrupted', 'duplicate'])
def test_visible_card_counts_even_if_no_text_follows_but_an_old_card_does_not(tmp_path, ending):
    sessions, jid, sid = seeded(tmp_path)
    proposal = dict(kind='recommendation', ids=['r'], material_ids=['lake'])
    at = '2026-11-28T23:59:00+08:00'
    with sessions() as db:
        session = db.get(Record, sid)
        release = db.get(Record, session.payload['release_id'])
        snapshot = album()
        snapshot['config']['policy'].update(quiet_start=0, quiet_end=0)
        release.payload = snapshot
        db.get(Job,jid).payload = {'revision':session.revision, 'purpose':'value_followup'}
        if ending == 'duplicate':
            action = CatalogExecutor(db, session, snapshot, session.revision)
            assert action.execute('present', proposal, 'prior')['presentation_id']
        db.commit()

    class Share:
        def __init__(self, _): pass
        async def stream(self, system, messages, *_):
            if messages[-1]['role']=='user':
                yield {'type':'tool','id':'photo','name':'present','arguments':json.dumps(proposal)}
                return
            if ending=='interrupted':
                with sessions() as db:
                    db.get(Record, sid).revision += 1
                    db.commit()
            if ending in ('caption','interrupted'):
                yield {'type':'text','text':'Here is the view.'}
            else:
                yield {'type':'tool','id':'end','name':'wait','arguments':'{"reason":"Enough for now"}'}

    with frozen_business_time(at):
        asyncio.run(_run_job(sessions, jid, Share))
    with sessions() as db:
        job = db.get(Job,jid)
        assert job.status == ('cancelled' if ending=='interrupted' else 'completed'), job.error
        session = db.get(Record, sid)
        assert session.payload.get('last_followup_at') == (None if ending=='duplicate' else at)
        cards = list(db.scalars(select(Record).where(Record.owner==sid, Record.kind=='presentation')))
        assert len(cards)==1
        if ending=='wait':
            assert job.result['presentation_id']==cards[0].id and not job.result['sent']
            assert session.payload['followup']['status']=='drafted'
        if ending=='duplicate':
            assert session.payload['followup']['status']=='waiting'
        messages = list(db.scalars(select(Record).where(Record.owner==sid, Record.kind=='message')))
        assert len(messages)==(2 if ending=='caption' else 1)
        for key in ('same-day','next-day'):
            db.add(Job(id=key, owner=sid, kind='followup', status='running', dedup_key=key,
                       payload={'revision':session.revision,'purpose':'value_followup'}))
        db.commit()
    with frozen_business_time(at):
        assert prepare_followup(sessions,'same-day') == (ending=='duplicate')
    with frozen_business_time('2026-11-29T00:01:00+08:00'):
        assert prepare_followup(sessions,'next-day')
