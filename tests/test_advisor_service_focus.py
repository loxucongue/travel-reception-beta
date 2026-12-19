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
    # Either entry into the pair must produce the same unresolved scope.
    receipt['fields']={'answer.again':receipt['fields']['answer.document']}
    next_step=continuation(snap,'sales',history)
    assert next_step['open_condition']['product_id']=='route' and 'clarification' not in next_step
    assert 'explanation' not in next_step['open_condition']
    revised_cfg=snap['config'].copy()
    revised_cfg['delivery_choices']=dict(snap['config']['delivery_choices'],answers={
        **snap['config']['delivery_choices']['answers'],'condition_terms':dict(answers['again'],ask_for='')})
    revised=compile_catalog_release(revised_cfg,snap['catalog'],trial=True)
    receipt['release_digest']=revised['digest']
    next_step=continuation(revised,'sales',history)
    assert next_step['open_condition']['explanation']=='answer.condition_terms'
    fields=menu(revised,{'_continuity':next_step})
    option=next(x['function'] for x in fields if x['function']['name']=='quick_reply')
    assert option['parameters']['properties']['choice']['enum']==['answer.condition_terms']
    name,args,error=decode_action('quick_reply',dict(choice='answer.condition_terms',locale='en'),fields,revised['config'])
    assert not error and name=='present' and args['reply_fields']==['answer.condition_terms']
    receipt['release_digest']=snap['digest']
    assert 'open_condition' not in continuation(snap,'platform',history)
    assert 'open_condition' not in continuation(dict(snap,digest='changed'),'sales',history)
    wire=menu(snap,{'_continuity':prev})
    assert decode_action('consult_guest',dict(purpose='acknowledgement',customer_message='Unsupported'),wire)[2]
    assert not decode_action('consult_guest',dict(purpose='other_subject',customer_message='Another area?'),wire)[2]
    history.insert(-1,event('assistant'))
    assert 'open_condition' not in continuation(snap,'sales',history)


def test_condition_blocks_relabelled_personal_finding_and_keeps_new_topics():
    snap=exercise()
    answers=snap['config']['delivery_choices']['answers']
    answers['again']=dict(answers['document'],fields_only=True)
    answers['document'].update(fields_only=True,clarify_with='again')
    snap=compile_catalog_release(snap['config'],snap['catalog'],trial=True)
    receipt=dict(release_digest=snap['digest'],product_id='route',fields={
        'answer.again':dict(public_digest=answers['document']['public_digest'],question={'topic':'travel_document_type'})})
    step=continuation(snap,'sales',[event('assistant',source_receipt=receipt),event('user')])
    condition=step['open_condition']
    wire=menu(snap,{'_continuity':step})
    def check(name,args):
        return decode_action(name,args,wire,snap['config'],condition=condition)[2]
    # A valid customer excerpt must not be a licence to narrow a bound or
    # declare a new concern answered using a paraphrased condition.
    claim=dict(field='concerns',state='known',quote='no more than 75',value='under 75',
               topic='review',concern_product='route')
    assert check('update_trip',claim)['reason']=='unverified_condition_claim'
    assert not check('update_trip',dict(claim,value=None))
    old=dict(field='travel_party',state='known',quote='friends',value='Travelling with friends',source_id='before')
    assert not decode_action('update_trip',old,wire,condition=condition,condition_sources={'now'})[2]
    assert decode_action('update_trip',dict(old,source_id='now'),wire,
                         condition=condition,condition_sources={'now'})[2]
    assert not check('update_trip',dict(claim,concern_product='different'))
    advice=dict(customer_message='So you are under 75.',asked_for=['travel_document_type'])
    assert check('present',dict(advice,kind='consultation'))['reason']=='unoffered_presentation_kind'
    for ids in ([],['route']):
        error=check('consult_guest',dict(advice,purpose='other_subject',ids=ids))
        assert error['reason']=='reviewed_condition_required' and not error['displayed']
    assert not check('consult_guest',dict(advice,purpose='other_subject',ids=['another']))
    assert not check('consult_guest',dict(purpose='other_subject',customer_message='What about May?',asked_for=['dates']))
    condition['repair_fields']=True
    wire=menu(snap,{'_continuity':step})
    assert check('consult_guest',dict(advice,purpose='other_subject'))['reason']=='action_not_open'
    assert not check('quote',dict(product_id='route'))
    assert not check('present',dict(kind='reply',ids=['route'],reply_fields=['answer.document']))
    assert 'consult_guest' in {t['function']['name'] for t in menu(snap,{})}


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
