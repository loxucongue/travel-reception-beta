from types import SimpleNamespace

import pytest

from beta.advisor_context import conversation_focus
from beta.advisor_service import continuation, practice_for_turn, prepare_contact_method
from beta.catalog_release import compile_catalog_release
from beta.catalog_runtime import system_context
from beta.turn_brief import decode_action
from test_receipt_focus import rule
from test_service_decisions import candidate,menu


def event(role,stamp='',**props):
    return SimpleNamespace(id=stamp,payload=dict(role=role,occurred_at=stamp,content='Sample',**props))


def exercise():
    snap=candidate()
    cfg=snap['config']
    cfg['delivery_choices']['practice']=[dict(rule(),after_return='Recheck the old estimate')]
    return compile_catalog_release(cfg,snap['catalog'],trial=True)


def context():
    return dict(active_release_id='r',recorded_introductions=[
        dict(product_id='route',release_id='r',complete=True)],
        conversation_focus={'progress':{'trigger':'guest_message'}},
        recent_quote_displays=[dict(product_id='route',release_id='r',has_price=True)])


def test_open_quote_does_not_override_pending_exchange_or_old_date():
    snap=exercise()
    ctx=context()
    rules=snap['config']['delivery_choices']['practice']
    for day,stage in [('01','after_question'),('06','after_return')]:
        history=[event('user','2026-11-01T00:23:00+00:00'),
                 event('assistant',asked_for=['composition']),
                 event('user',f'2026-11-{day}T00:24:00+00:00')]
        ctx['conversation_focus']=focus=conversation_focus(history)
        cue=practice_for_turn(rules,'sales',ctx,focus,[{'id':'route'}])
        assert cue['stage']==stage and cue['price_seen_before']
        assert focus['progress']['guest_interval_hours']==(int(day)-1)*24
        assert not prepare_contact_method(snap,'sales',ctx)
    assert 'guest_interval_hours' not in conversation_focus([event('user'),event('user')])['progress']


def test_conditional_credential_survives_timer_without_becoming_a_finding():
    snap=exercise()
    answers=snap['config']['delivery_choices']['answers']
    answers['again']=dict(answers['document'],fields_only=True)
    answers['document'].update(fields_only=True,clarify_with='again')
    snap=compile_catalog_release(snap['config'],snap['catalog'],trial=True)
    receipt=dict(release_digest=snap['digest'],product_id='route',fields={
        'answer.document':dict(public_digest=answers['document']['public_digest'],question={'topic':'travel_document_type'})})
    history=[event('assistant',source_receipt=receipt),event('assistant',scheduled_service=True),event('user')]
    prev=continuation(snap,'sales',history)
    assert prev['open_condition']['clarify']=='answer.again'
    wire=menu(snap,{'_continuity':prev})
    assert decode_action('consult_guest',dict(purpose='acknowledgement',customer_message='Unsupported'),wire)[2]
    assert not decode_action('consult_guest',dict(purpose='other_subject',customer_message='Another area?'),wire)[2]
    history.insert(-1,event('assistant'))
    assert 'open_condition' not in continuation(snap,'sales',history)


def test_sales_method_can_be_ready_without_contact_gating_guest_answers():
    snap=exercise()
    ctx=context()
    assert prepare_contact_method(snap,'sales',ctx)
    ready=dict(ctx,_prepared_contact=True)
    methods,_=system_context(snap,'sales',ready)
    assert len([x for x in methods if x['name']=='contact'])==1
    def offered(index):
        return next(t['function']['parameters']['properties'] for t in menu(snap,index)
                    if t['function']['name']=='quick_reply')
    assert 'invitation' in offered(ready)
    assert 'invitation' not in offered(dict(ready,_invitation_permission='declined'))
    for patch in [dict(human_control=True),dict(_invitation_permission='declined'),
                  dict(recorded_contact_invitations=[{}]),dict(active_release_id='changed'),
                  dict(recent_quote_displays=[])]:
        assert not prepare_contact_method(snap,'sales',dict(ctx,**patch))
