"""Check reviewed service menu, durable action and no-action channels together."""
import asyncio
import json
from copy import deepcopy

import pytest
from beta.advisor_delivery import visible_contracts
from beta.advisor_service import outreach_menu, outreach_allowed
from beta.catalog_release import compile_catalog_release,release_tool_contracts
from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.turn_brief import decode_action, tool_menu
from test_advisor_execution_receipts import env
from test_advisor_service import trial
from test_advisor_delivery import agent,messages
from test_guided_delivery import records


def candidate():
    base=trial()
    cfg=base['config']
    cfg['delivery_choices'].update(reviewed_service_actions=True,reviewed_photos_only=True)
    return compile_catalog_release(cfg,base['catalog'],trial=True)


def menu(snap,ctx):
    cfg=snap['config']
    return tool_menu(visible_contracts(release_tool_contracts(snap),cfg,'sales',ctx),cfg,ctx)


def test_scoped_question_and_genuine_change_of_subject():
    snap=candidate()
    normal=menu(snap,{})
    wire=menu(snap,{'_continuity':{'open_condition':{'product_id':'route'}}})
    speech={'customer_message':'Unverified assertion.'}
    assert decode_action('consult_guest',speech,wire)[2]['reason']=='unresolved_service_question'
    assert decode_action('consult_guest',speech,normal)[2] is None
    other={'customer_message':'We can also look at another trip.'}
    name,args,error=decode_action('consult_guest',dict(other,purpose='other_subject'),wire)
    assert name=='consult_guest' and args==other and not error
    assert decode_action('quote',{'product_id':'route'},wire)[2] is None


def test_outreach_has_both_active_service_and_wait():
    snap=candidate()
    cfg=snap['config']
    normal=menu(snap,{})
    before=deepcopy(normal)
    wire=outreach_menu(normal,cfg)
    assert normal==before
    names={x['function']['name'] for x in wire}
    assert {'show_detail','wait','present','quick_reply'}<=names
    assert not {'consult_guest','show_introduction','update_trip','schedule_followup'}&names
    assert decode_action('consult_guest',{'customer_message':'Invented'},wire)[2]['reason']=='action_not_open'
    _,args,error=decode_action('quick_reply',dict(choice='party',locale='en'),wire,cfg)
    assert not error and outreach_allowed(cfg,args)
    assert not outreach_allowed(cfg,dict(args,asked_for=['dates']))
    assert not outreach_allowed(cfg,dict(args,customer_message='Something else'))
    assert outreach_allowed(cfg,dict(kind='reply',ids=['route'],display_language='zh',reply_fields=['stay_pattern']))
    assert not outreach_allowed(cfg,dict(kind='reply',reply_fields=['stay_pattern'],related_advice='Another claim'))


def test_server_refuses_free_prose_on_timer_but_still_accepts_normal_advice(env):
    snap=candidate()
    with env[0]() as db:
        job=db.get(Job,'j')
        job.kind='followup'
        job.payload={**job.payload,'purpose':'value_followup'}
        db.flush()
        e=agent(db,snap)
        raw=dict(kind='consultation',customer_message='Unverified statement.',display_language='en')
        assert e.execute('present',raw,'bad')['reason']=='choose_available_service_or_wait'
        assert not messages(db) and not records(db,'presentation')
        job.kind='reply'
        db.flush()
        assert e.execute('present',raw,'ok')['status']=='success'


@pytest.mark.parametrize('bare',[True,False])
def test_proactive_stream_cannot_leak_unverified_drafts(env,bare):
    sessions,_=env
    snap=candidate()
    with sessions() as db:
        db.get(Record,'r').payload=snap
        job=db.get(Job,'j')
        job.kind='followup'
        job.payload={**job.payload,'purpose':'value_followup'}
        db.commit()

    class Provider:
        def __init__(self,profile):pass
        async def stream(self,system,history,tools,*args,**kwargs):
            names={t['function']['name'] for t in tools}
            assert 'consult_guest' not in names and 'quick_reply' in names
            yield dict(type='text',text='Draft about an unverified hotel.')
            with sessions() as db:
                assert not (db.get(Job,'j').result or {}).get('draft')
            if not bare:
                yield dict(type='tool',name='quick_reply',id='q',arguments=json.dumps(dict(choice='party',locale='en')))
    if bare:
        with pytest.raises(ValueError,match='reviewed action'):
            asyncio.run(reception(sessions,'j',Provider))
    else:
        asyncio.run(reception(sessions,'j',Provider))
    with sessions() as db:
        expected=[] if bare else ['How many?']
        assert [m.payload['content'] for m in messages(db)]==expected


def test_open_condition_cannot_promote_a_guest_bound_to_a_personal_verdict(env):
    from beta.db import put
    sessions, _ = env
    snap = candidate()
    cfg = snap['config']
    answers = cfg['delivery_choices']['answers']
    answers['document'].update(fields_only=True)
    answers['narrow'] = deepcopy(answers['document'])
    answers['document']['clarify_with'] = 'narrow'
    answers['terms']['fields_only'] = True
    snap = compile_catalog_release(cfg,snap['catalog'],trial=True)
    with sessions() as db:
        db.get(Record,'r').payload=snap
        earlier=agent(db,snap).execute('present',dict(kind='reply',ids=['route'],
            display_language='en',reply_fields=['answer.narrow']),'last')
        assert earlier['status']=='success'
        put(db,'message',{'role':'user','content':'no more than 75'},owner='s',id='bound')
        db.commit()
    steps = [
        ('present',dict(kind='reply',ids=['route'],display_language='en',
                        reply_fields=['answer.terms'],follow_up='Your documents?')),
        ('update_trip',dict(field='concerns',state='known',quote='no more than 75',source_id='bound',
                            topic='eligibility',value='strictly under 75',concern_product='route')),
        ('consult_guest',dict(purpose='other_subject',answer_to='eligibility',
                              customer_message='You are under 75.')),
        ('present',dict(kind='reply',ids=['route'],display_language='en',reply_fields=['answer.terms']))]
    class Replay:
        def __init__(self,profile): pass
        async def stream(self,system,history,tools,*args,**kwargs):
            assert 'open_condition' in system
            if len(steps)<4:
                assert 'consult_guest' not in {t['function']['name'] for t in tools}
            name,args=steps.pop(0)
            yield dict(type='tool',name=name,id='t'+str(len(steps)),arguments=json.dumps(args))
    asyncio.run(reception(sessions,'j',Replay))
    with sessions() as db:
        assert not steps and db.get(Job,'j').status=='completed'
        trip=db.get(Record,'t').payload
        assert not trip['concerns'] and not trip['pending_questions']
        assert len(messages(db))==2
        assert messages(db)[-1].payload['content'].endswith('Terms for this route')
        reasons={t.payload['result'].get('reason') for t in records(db,'tool')}
        assert {'unverified_condition_claim','reviewed_fields_only','action_not_open'}<=reasons
