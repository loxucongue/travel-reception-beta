"""Exercise offer selection, final customer text and committed receipts without a provider."""
from copy import deepcopy

import pytest

from beta.advisor_delivery import execution_call, visible_contracts
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.communication import invitation_context
from beta.db import Record
from beta.turn_brief import tool_menu, decode_action
from test_advisor_delivery import agent, messages, line
from test_advisor_execution_receipts import env
from test_guided_delivery import fixture_data, records
from test_sales_quote_options import QUERY


def trial(enabled=True):
    cfg,graph=fixture_data()
    d=cfg['delivery_choices']
    d['single_delivery']=enabled
    d['self_service']=True
    d['short_replies']={'share':{'text':line('I can send the comparison.')}}
    d['answers']={k:v for k,v in d['answers'].items() if not v.get('promise_here')}
    return compile_catalog_release(cfg,graph,trial=True)


def menu(snap,mode='sales',**options):
    cfg=snap['config']
    scope={'_prepared_contact':True,**options}
    return tool_menu(visible_contracts(release_tool_contracts(snap),cfg,mode,scope),cfg,scope)


def wire(snap,raw,tool='consult_guest',**options):
    offered=menu(snap,**options)
    name,args,error=decode_action(tool,raw,offered,snap['config'])
    assert not error
    name,args=execution_call(name,args,offered)
    assert name=='present'
    return args


def test_default_wire_unchanged_and_candidate_has_independent_paths():
    before=trial(False)
    assert 'single_delivery' not in before['config']['delivery_choices']
    def fields(s,mode='sales'):
        return {t['function']['name']:t['function']['parameters']['properties'] for t in menu(s,mode)}
    old=fields(before)['consult_guest']
    assert old['invitation']['type']=='string' and 'quote_source_id' not in old
    snap=trial()
    props=fields(snap)
    assert props['quick_reply']['invitation']['type']=='string'
    assert props['consult_guest']['invitation']['required']==['option','excerpt']
    assert 'quote_source_id' in props['consult_guest']
    assert all('invitation' not in v for v in fields(snap,'platform').values())
    assert 'invitation' not in props['present']
    cfg,g=fixture_data()
    cfg['delivery_choices']['single_delivery']=True
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,g,trial=True)


@pytest.mark.parametrize('lang,script,body,excerpt',[
    ('zh','Hant','收到～方便加您的 LINE 嗎？我可以把資料整理在一起。','方便加您的 LINE 嗎？'),
    ('zh','Hans','我可以把交通方案放在一起。\n要不要留一下 LINE 呀？','要不要留一下 LINE 呀？'),
    ('en',None,'I can put both options together. Would LINE work for you?','Would LINE work for you?')])
def test_advisor_owns_complete_contact_text_and_receipt_survives_restart(env,lang,script,body,excerpt):
    snap=trial()
    raw=dict(customer_message=body,display_language=lang,invitation=dict(option='line',excerpt=excerpt))
    if script:
        raw['chinese_script']=script
    args=wire(snap,raw)
    assert raw['invitation']['excerpt']==excerpt
    with env[0].begin() as db:
        e=agent(db,snap)
        result=e.execute('present',args,'offer')
        assert result['status']=='success'
        assert e.execute('present',args,'offer')==result
        assert e.execute('present',args,'repeat')['reason']=='first_invitation_already_recorded'
    with env[0]() as db:
        msg,=messages(db)
        assert msg.payload['content']==body
        assert msg.payload['asked_for']==['channel']
        receipt,=invitation_context(db,'s')['recorded_contact_invitations']
        assert receipt['request']['question']==excerpt
        assert receipt['request']['owner']=='advisor'
        assert receipt['message_id']==msg.id and not receipt['delivery_confirmed']


def test_only_reviewed_offer_can_append_a_question(env):
    snap=trial()
    args=wire(snap,dict(choice='share',locale='en',invitation='line'),tool='quick_reply')
    with env[0]() as db:
        e=agent(db,snap)
        forged=dict(args,customer_message='A different offer.')
        assert e.execute('present',forged,'forged')['reason']=='unverified_contact_offer'
        assert not messages(db)
        result=e.execute('present',args,'valid')
        assert result['status']=='success'
        msg,=messages(db)
        assert msg.payload['content']=='English I can send the comparison.\nEnglish LINE?'
        request,=records(db,'contact_invitation')
        assert request.payload['request']['owner']=='reviewed'


@pytest.mark.parametrize('body',['I can help.','LINE? LINE?'])
def test_unmatched_or_duplicated_excerpt_never_creates_a_receipt(env,body):
    snap=trial()
    args=wire(snap,dict(display_language='en',customer_message=body,
                        invitation=dict(option='line',excerpt='LINE?')))
    with env[0]() as db:
        e=agent(db,snap)
        result=e.execute('present',args,'malformed')
        assert result['reason']=='invalid_contact_excerpt' and not result['displayed']
        assert not records(db,'contact_invitation') and not messages(db)
        with pytest.raises(ValueError):
            wire(snap,dict(customer_message=body,invitation='line'))


def test_an_earlier_open_menu_cannot_authorize_contact_after_revocation(env):
    snap=trial()
    raw=dict(display_language='en',customer_message='Share via LINE?',invitation=dict(option='line',excerpt='LINE?'))
    args=wire(snap,raw)
    with env[0]() as db:
        user=db.get(Record,'u')
        user.payload={**user.payload,'content':'Stay here please'}
        db.flush()
        result=agent(db,snap).execute('update_communication',
            dict(field='external_consent',value='declined',source_id='u',quote='Stay here please'),'no')
        assert result['status']=='success'
        assert agent(db,snap).execute('present',args,'declined')['status']=='not_applicable'
        assert not messages(db) and not records(db,'contact_invitation')


def sourced_tour_start(db,executor):
    guest=db.get(Record,'u')
    words='Please start the local itinerary on 2027-04-02.'
    guest.payload={**guest.payload,'content':words}
    db.flush()
    result=executor.execute('update_trip',dict(field='dates',topic='start',state='known',source_id='u',
        quote=words,date_choices=dict(meaning='local_service',relation='alternatives',
            alternatives=[dict(year=2027,month=4,day=2)])),'travel-date')
    assert result['status']=='success'


def test_quote_delivery_needs_an_explicit_current_source_and_commits_card_with_text(env):
    snap=trial()
    raw=dict(customer_message='Here is the comparison. Which date works?',ids=['route'],verification=None,
             display_language='en',quote_source_id='calc')
    args=wire(snap,raw)
    with frozen_business_time('2027-02-16T12:00:00+08:00'),env[0].begin() as db:
        e=agent(db,snap)
        sourced_tour_start(db,e)
        assert e.execute('quote',deepcopy(QUERY),'calc')['quote_record_id']=='calc'
        assert not records(db,'presentation')
        for i,bad in enumerate([dict(args,attached_quote='unavailable'),dict(args,ids=['r']),
                                  dict(args,invitation='line',contact_excerpt='Which date works?')]):
            assert e.execute('present',bad,f'bad{i}')['status']=='not_applicable'
        assert not messages(db) and not records(db,'presentation')
        outcome=e.execute('present',args,'show')
        assert outcome['status']=='success'
        assert e.execute('present',args,'show')==outcome
        assert e.execute('present',args,'repeat')['status']=='not_applicable'
        card,=records(db,'presentation')
        msg,=messages(db)
        assert outcome['presentation_id']==card.id==msg.payload['source_receipt']['presentation_id']
        assert card.payload['quote_source_id']=='calc' and msg.payload['content']==raw['customer_message']
        assert not records(db,'contact_invitation')


def test_stale_quote_blocks_both_parts_and_never_suppresses_ordinary_advice(env):
    snap=trial()
    raw=dict(customer_message='Let’s compare the options.',ids=['route'],display_language='en',verification=None)
    with env[0].begin() as db:
        e=agent(db,snap)
        with frozen_business_time('2027-02-16T12:00:00+08:00'):
            sourced_tour_start(db,e)
            assert e.execute('quote',QUERY,'calc')['quote_record_id']=='calc'
        with frozen_business_time('2027-02-17T12:00:00+08:00'):
            args=wire(snap,dict(raw,quote_source_id='calc'))
            assert e.execute('present',args,'old')['reason']=='quote_context_changed'
            assert not records(db,'presentation') and not messages(db)
            assert e.execute('present',wire(snap,raw),'plain')['status']=='success'
            assert len(messages(db))==1 and not records(db,'presentation')


@pytest.mark.parametrize('field', ['tip', 'room_supplement'])
@pytest.mark.parametrize('free_text', ['related_advice', 'follow_up'])
def test_unconfirmed_fee_does_not_gain_free_form_terms(env, field, free_text):
    snap = trial()
    args = dict(kind='reply', ids=['r'], display_language='zh', chinese_script='Hant',
                reply_fields=[field])
    with env[0]() as db:
        executor = agent(db, snap)
        rejected = executor.execute('present', {**args, free_text: '自行決定即可。'}, 'mixed')
        assert rejected['reason'] == 'reviewed_fields_only' and rejected['retryable']
        assert not rejected['displayed'] and not rejected['state_changed']
        assert not messages(db) and not records(db, 'presentation') and not records(db, 'deliverable')
        result = executor.execute('present', args, 'retry')
        assert result['fields'][field]['amount_due'] is None
        assert len(messages(db)) == 1
        assert '自行決定' not in messages(db)[0].payload['content']
    definition = next(t['function'] for t in menu(snap) if t['function']['name']=='present')
    assert field in definition['parameters']['properties']['reply_fields']['description']


def test_fee_composition_does_not_change_the_previous_release(env):
    with env[0]() as db:
        args = dict(kind='reply', ids=['r'], display_language='zh', chinese_script='Hant',
                    reply_fields=['tip'], related_advice='您可以先討論看看。')
        result = agent(db, trial(False)).execute('present', args, 'previous')
        assert result['status']=='success' and result['has_advisor_preface']
