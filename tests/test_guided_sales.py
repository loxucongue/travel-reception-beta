"""Evidence-scoped advisor examples, communication and scheduled review."""
from copy import deepcopy
import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from beta.advisor_context import conversation_focus
from beta.advisor_dialogue import AdvisorExample, sourced_progress
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_context, system_text
from beta.db import Record
from beta.followup_context import _review_basis, review_exchange
from beta import followup_opportunities as opportunities
from scripts.advisor_guided_sales import guide_sales
from test_advisor_delivery import setup
from test_advisor_dialogue import situation, requested
from test_au_contact_window import sessions
from test_followup_opportunities import request as followup_request


@pytest.fixture
def guided_snapshot():
    cfg, graph = setup()
    cfg['delivery_choices'].update(combined_answers=True, guided_delivery=True)
    quoted = next(i for i in cfg['advisor_examples'] if i['mode']=='sales' and i['occasion']=='quoted')
    quoted.update(sample='example with channel', service_line='service without channel', includes_invitation=True)
    return compile_catalog_release(cfg, graph, trial=True)


def claim(words, event='guest', state='known'):
    return dict(state=state, value='friends', evidence=[
        dict(source_id=event, source_kind='customer_event', quote=words)])


def bubble(key, text, role='user'):
    return SimpleNamespace(id=key, payload=dict(role=role, content=text))


def test_talking_about_companions_is_not_a_sharing_cue(guided_snapshot):
    snap = guided_snapshot
    ctx = situation('朋友')
    ctx['trip']['travel_party'] = claim('朋友')
    original = deepcopy(ctx)
    methods, data = system_context(snap, 'sales', ctx)
    guest = data['conversation_focus']['current_guest']
    assert guest['exchange']['current_topics_by_guest_event'] == {'guest':['travel_party']}
    assert 'share_help_if_relevant' not in guest
    assert all('field_practice' not in m for m in methods)
    wire = system_text(snap, 'sales', ctx)
    assert 'contact_choices' in wire and 'service without channel' not in wire
    assert 'example with channel' not in wire
    assert original == ctx


def test_discussion_offers_an_example_not_an_action(guided_snapshot):
    snap = guided_snapshot
    ctx = situation('回去商量')
    ctx['trip']['decision_participants'] = claim('回去商量')
    wire = system_text(snap, 'sales', ctx)
    assert 'service without channel' in wire and 'example with channel' not in wire
    assert 'example with channel' in system_text(snap, 'sales', requested(snap,ctx))
    # Reading the method still reveals permitted actions. The demonstration
    # additionally needs evidence, independently of the language used.
    words = 'We want to discuss this together'
    ctx = situation(words)
    early = system_text(snap, 'sales', requested(snap,ctx))
    assert 'example with channel' not in early and 'service without channel' not in early
    assert '"contact_choices":{"line":"LINE"}' in early
    ctx['trip']['decision_participants'] = claim(words)
    assert 'example with channel' in system_text(snap, 'sales', requested(snap,ctx))
    for retry in (requested(snap,ctx,current=False), requested(snap,ctx,status='not_applicable')):
        assert 'example with channel' not in system_text(snap,'sales',retry)


@pytest.mark.parametrize('overrides', [
    dict(recorded_contact_invitations=[{'source_revision':1}]),
    dict(_invitation_permission={'blocked':'not_yet'}),
    dict(contact_review={'status':'valid'}),
    dict(communication={'external_consent':{'state':'known','value':'declined',
         'evidence':claim('不加')['evidence']}}),
    dict(invitation_history={'has_older':True}),
    dict(image_review_pending=True),
])
def test_current_skill_read_cannot_reopen_an_invitation(guided_snapshot,overrides):
    snap = guided_snapshot
    ctx = {**situation('我想商量但不加'), **overrides}
    ctx['trip']['decision_participants'] = claim('我想商量')
    for mode in ('sales','platform'):
        wire = system_text(snap, mode, requested(snap, ctx))
        assert 'service without channel' not in wire and 'example with channel' not in wire


def test_only_current_unanswered_customer_bubbles_support_a_suggestion(guided_snapshot):
    snap = guided_snapshot
    ctx = situation()
    ctx['trip']['decision_participants'] = claim('We will discuss', 'prior')
    msgs = [bubble('prior', 'We will discuss'), bubble('guest', 'thanks')]
    ctx['conversation_focus'] = conversation_focus(msgs)
    assert 'service without channel' in system_text(snap, 'sales', ctx)
    msgs.insert(1, bubble('a','ok','assistant'))
    ctx['conversation_focus'] = conversation_focus(msgs)
    assert 'service without channel' not in system_text(snap, 'sales', ctx)
    ctx['conversation_focus'] = conversation_focus(msgs,timed=True)
    assert 'service without channel' not in system_text(snap, 'sales', ctx)
    assert not sourced_progress({'travel_party':claim('x',state='inferred'),
                                'current_priority':claim('y')}, {'guest':'x'})


def test_timer_references_only_open_guest_questions_and_current_sources():
    history = list(enumerate([bubble('a','already said','assistant'), bubble('u','cost'),
                              bubble('v','sharing'),bubble('w','old issue')],1))
    trip = {'decision_participants':claim('sharing','v'), 'current_priority':claim('already','a'),
            'interests':{'lost':claim('not in conversation','u')}}
    q = dict(session_id='s', source_id='w', quote='old issue', status='open', product_id='r')
    questions = [{**q,'status':'answered'}, {**q,'session_id':'elsewhere'}, {**q,'product_id':'other'},
                 {**q,'quote':'not said'}, {**q,'source_id':'u','quote':'cost','status':'partial'}]
    assert _review_basis(trip, history, 'r', questions, 's') == [
        {'guest_position':3, 'recorded_subjects':['decision_participants']},
        {'guest_position':2, 'recorded_subjects':['partial_question']}]


def test_short_value_review_can_offer_evidence_without_a_contact_request(sessions):
    with followup_request(sessions,topics=True) as (db, job, session, _, snap):
        task = SimpleNamespace(payload=dict(purpose='value_followup', opportunity=dict(stage='short',product_id='r')))
        release = db.get(Record, session.payload['release_id'])
        history = [db.get(Record,job.payload['message_id'])]
        assert 'options' not in review_exchange(db,session,history,[],job=task)['opportunity']
        release.payload = {**snap,'config':{**snap['config'],'delivery_choices':{'guided_delivery':True}}}
        opportunity = review_exchange(db,session,history,[],job=task)['opportunity']
        assert {t['topic_id'] for t in opportunity['options']} == {'room','lake','detail'}
        assert 'previously_displayed' not in opportunity


def test_new_questions_do_not_requalify_an_old_timer(monkeypatch):
    snap = dict(digest='d', config=dict(delivery_choices={'guided_delivery':True}, policy={}))
    session = SimpleNamespace(payload=dict(mode='sales',release_id='R'))
    data = dict(stage='daily',release_id='R',digest='d',mode='sales',market='',
                guest_id='G',product_id='r',question_sources=['1','2','3'], quote_id=None)
    task = SimpleNamespace(payload=dict(purpose='contact_invitation',opportunity=data))
    for name,result in (('_focus','r'),('_stop',None),('invitation_recorded',False)):
        monkeypatch.setattr(opportunities,name,lambda *a,v=result:v)
    monkeypatch.setattr(opportunities,'_question_sources',lambda *a:['1','2','3'])
    assert not opportunities.review_block(None,session,snap,task,'G')
    monkeypatch.setattr(opportunities,'_question_sources',lambda *a:['1','2','4'])
    assert opportunities.review_block(None,session,snap,task,'G') == 'consultation_evidence_changed'


def test_guidance_does_not_rewrite_other_market_permissions_or_approve_examples():
    base = (Path(__file__).resolve().parents[1] / 'private/reception-alignment-20261218'
            / '7eb88f1433c9-17b9f64ab714-2c2d667c/candidate.json')
    if not base.is_file():
        pytest.skip('Private frozen candidate is not in the repository')
    original = json.loads(base.read_bytes())['config']
    cfg = guide_sales(original)
    assert cfg['delivery_choices'] == {**original['delivery_choices'], 'guided_delivery':True}
    for mode in ('sales','au_chinese','en_advisor'):
        rows = [AdvisorExample.model_validate(row) for row in cfg['advisor_examples']
                if row['mode']==mode and row.get('includes_invitation')]
        assert all(r.status=='candidate' for r in rows)
        assert {r.occasion for r in rows} == {'introduced','quoted','quote_only'}
    for k in original['modes'].keys()-{'sales'}:
        assert cfg['modes'][k] == original['modes'][k]


def test_wire_audit_detects_a_wrong_or_unverified_automatic_example(guided_snapshot):
    from scripts.advisor_coaching_coverage import checked_input
    ctx = situation('一起商量')
    ctx['trip']['decision_participants'] = claim('一起商量')
    wire = system_text(guided_snapshot,'sales',ctx)
    def inspect(text):
        return checked_input({'model':'deepseek-flash','messages':[
            {'role':'system','content':text}]},guided_snapshot)
    proof = inspect(wire)
    assert proof['occasion']=='quoted' and proof['automatic']==['contact']
    with pytest.raises(ValueError,match='Unverified guided example'):
        inspect(wire.replace('service without channel','different guidance'))


def test_companions_plus_a_skill_read_do_not_manufacture_a_sharing_example(guided_snapshot):
    ctx = situation('朋友')
    ctx['trip']['travel_party'] = claim('朋友')
    wire=system_text(guided_snapshot,'sales',requested(guided_snapshot,ctx))
    assert 'contact_choices' in wire
    assert 'example with channel' not in wire and 'service without channel' not in wire


def test_skill_loaded_before_any_claim_never_invents_a_sharing_scene(guided_snapshot):
    ctx = situation('朋友')
    for changed in ({}, {'travel_party':claim('朋友')}, {'travel_party':claim('朋友'),
                    'decision_participants':claim('朋友', state='inferred')}):
        ctx['trip'].update(changed)
        wire = system_text(guided_snapshot,'sales',requested(guided_snapshot,ctx))
        assert 'example with channel' not in wire and 'service without channel' not in wire
        assert '"contact_choices":{"line":"LINE"}' in wire
