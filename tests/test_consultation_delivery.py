from copy import deepcopy
import json
from types import SimpleNamespace

import pytest
from sqlalchemy import select

from beta.catalog_actions import Present
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_runtime import system_context, system_text
from beta.communication import invitation_context
from beta.consultation_delivery import prior_closings, exchange_evidence
from beta.context import latest_discussion
from beta.db import Record
from test_advisor_execution_receipts import env
from test_advisor_dialogue import sample, config, situation, requested


def prepared():
    cfg=config()
    cfg['consultation_closing']=True
    return compile_catalog_release(cfg,sample()['catalog'],trial=True)


def mixed():
    return dict(kind='consultation', customer_message='I can give you the two options side by side.',
                ids=['r'], invitation='May I send them on LINE?',asked_for=['channel'])


def test_release_signs_the_public_mixed_answer_contract_and_old_versions_do_not_offer_it():
    old=sample()
    new=prepared()
    assert old['digest']!=new['digest'] and new['catalog']==old['catalog']
    assert 'consultation_closing' not in old['config']
    before={x['function']['name']:x for x in release_tool_contracts(old)}
    after={x['function']['name']:x for x in release_tool_contracts(new)}
    assert [key for key in before if before[key]!=after[key]]==['present']
    assert 'consultation or reply' in after['present']['function']['parameters']['properties']['invitation']['description']
    tampered=deepcopy(new)
    tampered['config']['consultation_closing']=False
    with pytest.raises(ValueError):
        release_tool_contracts(tampered)


def test_mixed_answer_persists_one_offer_route_and_no_implicit_selection_or_consent(env):
    factory,_=env
    snap=prepared()
    with factory() as db:
        s=db.get(Record,'s')
        e=CatalogExecutor(db,s,snap,s.revision,origin_job_id='j')
        args=mixed()
        first=e.execute('present',args,'send')
        assert first['turn_complete'] and not first['delivery_confirmed']
        assert e.execute('present',args,'send')==first
        assert 'communication' not in s.payload
        db.commit()
    with factory() as db:
        receipt=invitation_context(db,'s')['recorded_contact_invitations']
        assert len(receipt)==1 and receipt[0]['content']==args['customer_message']+'\n'+args['invitation']
        assert latest_discussion(db,'s')==dict(message_id=first['message_id'],release_id='r',ids=['r'])
        assert db.get(Record,first['message_id']).payload['asked_for']==['channel']
        assert db.get(Record,'t').payload.get('selected_route',{}).get('value') is None
        s=db.get(Record,'s')
        s.revision+=1
        db.flush()
        later=CatalogExecutor(db,s,snap,s.revision)
        assert later.execute('present',args,'repeat')['reason']=='first_invitation_already_recorded'
        assert len(list(db.scalars(select(Record).where(Record.kind=='contact_invitation'))))==1
        retry=later.execute('present',dict(kind='consultation',customer_message='Here they are.'),'retry')
        assert retry['turn_complete']


@pytest.mark.parametrize('block',['old','hidden','mode','declined','contact','after_quote','stale','human'])
def test_blocked_mixed_actions_leave_neither_visible_text_nor_promises(env,block):
    factory,_=env
    snap=sample() if block=='old' else prepared()
    args=mixed()
    args['commitment']={'excerpt':args['customer_message']}
    with factory() as db:
        s=db.get(Record,'s')
        revision=s.revision
        if block=='hidden':
            args['ids']=['absent']
        elif block=='mode':
            s.payload={**s.payload,'mode':'platform'}
        elif block=='stale':
            s.revision+=1
        elif block=='human':
            s.payload={**s.payload,'handoff':True}
        elif block=='after_quote':
            from beta.business_clock import business_now
            snap['config']['modes']['sales']['contact_followup_minutes']=180
            s.payload={**s.payload,'latest_priced_display':dict(at=business_now().isoformat(),release_id='r')}
        elif block in ('declined','contact'):
            key,value=('external_consent','declined') if block=='declined' else ('contact_status','provided')
            s.payload={**s.payload,'communication':{key:{'state':'known','value':value,
                    'evidence':[{'source_id':'u','source_kind':'customer_event'}]}}}
        db.flush()
        result=CatalogExecutor(db,s,snap,revision,origin_job_id='j').execute('present',args,'blocked')
        assert result['status']=='not_applicable'
        assert not list(db.scalars(select(Record).where(Record.kind.in_(['contact_invitation','deliverable']))))
        assert not list(db.scalars(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant')))


def test_repeated_clause_rejected_without_rewriting_text():
    args=mixed()
    args['customer_message']+=' '+args['invitation']
    with pytest.raises(ValueError,match='duplicate'):
        Present(**args)


def test_previous_plain_text_endings_are_only_conversation_evidence():
    rows=[SimpleNamespace(payload={'role':role,'content':content,'action':action})
          for role,content,action in [('user','Secret contact',None),('assistant','x'*550+'my words','consultation'),
                                      ('assistant','private note','work_status'),('assistant','receipt','contact_receipt')]]
    source=prior_closings(rows)
    assert len(source)==1 and source[0]['partial'] and source[0]['last_words'].endswith('my words')
    ctx=situation('My friend needs time.')
    ctx['_prior_closings']=source
    before=deepcopy(ctx)
    snap=prepared()
    methods,data=system_context(snap,'sales',ctx)
    focus=data['conversation_focus']
    assert 'introduction' not in [m['name'] for m in methods]
    assert focus['current_guest']['contact']['recent_endings_as_history']==source
    assert focus['current_guest']['conversation_receipt']['earlier_invitation'] is None
    assert focus['next_exchange']['first_offer_available'] is None
    assert focus['next_exchange']['guest_words']=='My friend needs time.'
    assert '_prior_closings' not in data and ctx==before
    text=system_text(snap,'platform',ctx)
    assert 'my words' not in text and 'recent_endings_as_history' not in text
    methods,_=system_context(snap,'sales',requested(snap,ctx,'introduction'))
    assert 'introduction' in [m['name'] for m in methods]


def test_calendar_only_surfaces_actual_local_service_claim_as_start():
    focus={'progress':{'trigger':'guest_message'},'current_guest':{
        'local_stay':{'guest_words':'Four days there'},'guest_sources':[
            {'guest_evidence':{'event_id':ev},'state':state,'event':kind}
            for ev,state,kind in [('a','known','arrival'),('b','known','departure'),
                                  ('c','inferred','local_service')]]}}
    ctx={'conversation_focus':focus}
    exchange_evidence(ctx,[])
    assert focus['transport_and_stay']['guest_local_start_sources']==[]
    focus['current_guest']['guest_sources'].append(
        dict(guest_evidence={'event_id':'d'},state='known',event='local_service'))
    exchange_evidence(ctx,[])
    assert focus['transport_and_stay']['guest_local_start_sources']==[{'event_id':'d'}]


def test_incomplete_display_never_triggers_done_or_discussion_example():
    ctx=situation('ok')
    ctx['recorded_introductions'][0].update(complete=False,next_item_index=1)
    methods,data=system_context(prepared(),'sales',ctx)
    assert 'introduction' in [m['name'] for m in methods]
    assert 'next_exchange' not in data['conversation_focus']
