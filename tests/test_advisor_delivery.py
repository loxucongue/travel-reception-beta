"""Exercise the public contract AND committed output. No live provider required."""
import json
from copy import deepcopy

import pytest
from sqlalchemy import select

from beta.advisor_delivery import (contact_choices, DeliveryPresent, public_basis,
    dated_connection, distinct_evidence, service_options)
from beta.catalog_execution import CatalogExecutor
from beta.catalog_release import compile_catalog_release, release_tool_contracts
from beta.catalog_runtime import system_text
from beta.catalog_service import CatalogService
from beta.communication import invitation_context, present_invitation
from beta.db import Record, put
from beta.presentation_context import model_tool_result
from test_advisor_execution_receipts import env
from test_advisor_dialogue import sample, config, situation


def line(t):
    return {'zh_hant':'繁 '+t,'zh_hans':'简 '+t,'en':'English '+t}


def setup():
    graph=sample()['catalog']
    cfg=config()
    cfg['consultation_closing']=True
    item=CatalogService(graph,mode='sales').entities['r']
    cfg['delivery_choices']={
        'channels':{'line':{'name':'LINE','modes':['sales'],'question':line('{channel}?'),
                             'display':dict(zh_hans='LINE',zh_hant='LINE',en='LINE')}},
        'answers':{'offer':{'product_id':'r','modes':['sales'],'public_digest':public_basis(item),
            'dimensions':['service_scope'],'fact_ids':['limit','detail'],'text':line('Qualified service')}}}
    return cfg,graph


def snapshot():
    return compile_catalog_release(*setup(),trial=True)


def messages(db):
    return [x for x in db.scalars(select(Record).where(Record.kind=='message',Record.owner=='s'))
            if x.payload['role']=='assistant']


def agent(db,snap):
    session=db.get(Record,'s')
    return CatalogExecutor(db,session,snap,session.revision,'j')


def test_release_contains_action_choices_for_this_trial_only():
    snap=snapshot()
    specs={t['function']['name']:t['function'] for t in release_tool_contracts(snap)}
    props=specs['present']['parameters']['properties']
    assert 'contact_invitation' not in props['kind']['enum']
    assert props['invitation']['enum']==['line']
    assert '$ref' in props['other_commitments']['items']
    assert props['other_commitments']['items']['$ref'].split('/')[-1] in specs['present']['parameters']['$defs']
    assert 'contact_choices' in system_text(snap,'sales',situation())
    assert 'contact_choices' not in system_text(snap,'platform',situation())
    assert 'contact_choices' not in system_text(snap,'sales',{**situation(),'_invitation_permission':{'blocked':'no'}})
    assert 'contact_choices' not in system_text(snap,'sales',{**situation(),'recorded_contact_invitations':[
        {'content':'ok','message_id':'z'}]})
    cfg,g=setup()
    for example in cfg['advisor_examples']:
        example['status']='approved'
    with pytest.raises(ValueError,match='Unapproved delivery choices'):
        compile_catalog_release(cfg,g,trial=False)


@pytest.mark.parametrize('change',['digest','product','fact','permissions','channel','scope','denied'])
def test_stale_or_ambiguous_choices_require_review(change):
    cfg,g=setup()
    opt=cfg['delivery_choices'];row=opt['answers']['offer']
    if change=='digest': row['public_digest']='c'*64
    if change=='product':row['product_id']='another'
    if change=='fact':row['fact_ids']=['secret']
    if change=='permissions':cfg['tools'].remove('read_catalog')
    if change=='channel':opt['channels']['line']['modes']=['platform']
    if change=='scope':row['modes']=['ghost']
    if change=='denied':opt['channels']['line']['modes']=['unknown']
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,g,trial=True)


def test_plain_help_is_not_an_invitation_and_invalid_contact_input_is_retryable(env):
    factory,_=env;snap=snapshot()
    with factory() as db:
        s=db.get(Record,'s')
        e=agent(db,snap)
        args=dict(kind='consultation',ids=['r'],customer_message='Want the pictures together?')
        for n,bad in enumerate([dict(args,invitation='Offer to share here?'),
                               dict(kind='contact_invitation',customer_message='I could help.')]):
            result=e.execute('present',bad,f'bad{n}')
            assert result['status']=='not_applicable'
        assert not messages(db) and not invitation_context(db,'s')['recorded_contact_invitations']
        assert present_invitation(db,s,snap,'Any string','j')['reason']=='contact_question_unverified'
        assert e.execute('present',args,'here')['status']=='success'
        assert len(messages(db))==1 and not invitation_context(db,'s')['recorded_contact_invitations']



@pytest.mark.parametrize('kind',['reply','consultation'])
@pytest.mark.parametrize('language,script,tag',[('zh','Hans','简'),('zh','Hant','繁'),('en',None,'English')])
def test_only_the_explicit_channel_action_creates_an_invitation_with_exact_display(env,kind,language,script,tag):
    factory,_=env;snap=snapshot()
    args=dict(kind=kind,ids=['r'],invitation='line',display_language=language,asked_for=['channel'])
    if script: args['chinese_script']=script
    if kind=='reply':
        args['reply_fields']=['answer.offer']
    else:
        args['customer_message']='I can put the outline together.'
    with factory() as db:
        e=agent(db,snap)
        result=e.execute('present',args,'first')
        assert result['status']=='success'
        db.commit()
        assert e.execute('present',args,'first')==result
        assert e.execute('present',args,'second')['status']=='not_applicable'
        one,=messages(db)
        request,=invitation_context(db,'s')['recorded_contact_invitations']
        assert request['request']['channel']=='LINE' and request['message_id']==one.id
        assert request['content']==one.payload['content']
        assert request['content'].splitlines()==[args.get('customer_message',tag+' Qualified service'),tag+' LINE?']
        assert one.payload['asked_for']==['channel']
        if kind=='reply':
            assert one.payload['source_receipt']['fields']['answer.offer']['fact_ids']==['limit','detail']


@pytest.mark.parametrize('blocked',['platform','declined','provided','external_declined','here_only','added'])
def test_a_contact_question_cannot_bypass_mode_or_guest_preference(env,blocked):
    factory,_=env;snap=snapshot()
    with factory() as db:
        s=db.get(Record,'s')
        if blocked=='platform':
            s.payload={**s.payload,'mode':'platform'}
        else:
            key,value,quote={
                'provided':('contact_status','provided','This is my LINE id test_only'),
                'declined':('proactive_permission','declined','Do not contact me again.'),
                'external_declined':('external_consent','declined','Do not add me.'),
                'here_only':('channel_preference','current_platform','Please stay here.'),
                'added':('contact_status','customer_reports_added','We are connected already.'),
            }[blocked]
            put(db,'message',{'role':'user','content':quote},owner='s',id='preference')
            db.flush()
            update=agent(db,snap).execute('update_communication',
                dict(field=key,value=value,source_id='preference',quote=quote),'state')
            assert update['status']=='success'
        db.flush()  # The executor locks and reloads the durable guest state before each call.
        result=agent(db,snap).execute('present',dict(kind='consultation',invitation='line',
                                           customer_message='Here is what I can do.'),'request')
        assert result['status']=='not_applicable'
        assert not messages(db) and not invitation_context(db,'s')['recorded_contact_invitations']


def test_two_promises_in_one_reply_retain_distinct_exact_clauses_and_owner(env):
    factory,_=env;snap=snapshot()
    args=dict(kind='consultation',customer_message='I will check the fare here. I will send you the itinerary.',
         commitment={'excerpt':'I will check the fare here.'},
         other_commitments=[{'excerpt':'I will send you the itinerary.','channel':'external'}])
    for extra in ['made up','I will check the fare here.']:
        with pytest.raises(ValueError):
            DeliveryPresent.model_validate(dict(args,other_commitments=[{'excerpt':extra}]))
    with factory() as db:
        e=agent(db,snap)
        record=e.execute('present',args,'two')
        db.commit()
        assert record==e.execute('present',args,'two')
        tasks=[x for x in db.scalars(select(Record).where(Record.kind=='deliverable'))]
        assert len(tasks)==2 and {t.payload['channel'] for t in tasks}=={'here','external'}
        assert all(t.owner=='s' and t.payload['source_id']==record['message_id'] and
                   t.payload['status']=='pending' and t.payload['excerpt'] in args['customer_message'] for t in tasks)


def test_cross_product_fact_availability_is_not_shared():
    view={'items':[{'kind':'route','id':'r','facts':[{'key':'included'}]},
                   {'kind':'route','id':'s','facts':[{'key':'food'}]}]}
    before=deepcopy(view['items'])
    distinct_evidence(view)
    assert view['items']==before
    scopes=view['separate_product_terms']['by_product']
    assert scopes['r']['unconfirmed_here']==['food']
    assert scopes['s']['unconfirmed_here']==['included']



def test_available_answer_needs_a_permitted_route_and_all_dependencies(env):
    factory,_=env;snap=snapshot()
    view=CatalogService(snap['catalog'],mode='sales').entities['r']
    assert 'answer.offer' in service_options(view,snap,'sales')['reply_fields']
    assert not service_options({**view,'id':'elsewhere'},snap,'sales')
    assert not service_options(view,snap,'platform')
    assert not service_options({**view,'facts':[q for q in view['facts'] if q['id']!='limit']},snap,'sales')
    with factory() as db:
        e=agent(db,snap)
        for key in ['answer.ghost','answer.offer']:
            if key=='answer.offer':
                snap['config']['delivery_choices']['answers']['offer']['public_digest']='a'*64
            r=e.execute('present',dict(kind='reply',ids=['r'],reply_fields=[key]),key)
            assert r['reason']=='answer_scope_unavailable'
        assert not messages(db)
    with pytest.raises(ValueError):
        DeliveryPresent(kind='reply',ids=['r'],reply_fields=['internal'])


def test_number_or_estimate_cannot_supply_first_day_and_corrected_start_removes_question(env):
    factory,_=env;snap=snapshot()
    evidence={'source_kind':'customer_event','source_id':'u','quote':'5 days'}
    trip={'duration':{'state':'known','value':{'scope':'local_itinerary','days':5},'evidence':[evidence]},
          'dates':{'train':{'state':'known','value':{'meaning':'arrival'}}}}
    assert not dated_connection({},'en')
    assert not dated_connection({**trip,'duration':{**trip['duration'],'state':'inferred'}},'en')
    for tag in ['en','zh_hant','zh_hans']:
        text,proof=dated_connection(trip,tag)
        assert proof=={'guest_event_id':'u','days':5,'locale':tag} and '5' in text
    with factory() as db:
        e=agent(db,snap)
        rec=db.get(Record,'t')
        rec.payload={**rec.payload,**trip}
        db.flush()
        call=dict(kind='reply',ids=['r'],reply_fields=['local_start_needed'])
        assert e.execute('present',call,'first')['status']=='success'
        rec.payload={**rec.payload,'dates':{'arrival':{'state':'known','value':{'meaning':'local_service'}}}}
        db.flush()
        assert e.execute('present',call,'later')['status']=='insufficient_data'
        assert len(messages(db))==1


@pytest.mark.parametrize('change',['no_label','wrong_name','extra_slot','missing_slot'])
def test_a_release_cannot_replace_a_request_with_an_arbitrary_service_offer(change):
    cfg,graph=setup()
    ch=cfg['delivery_choices']['channels']['line']
    if change=='no_label':
        ch['display']['zh_hans']=''
    if change=='wrong_name':
        ch['display']['en']='Another channel'
    if change=='extra_slot':
        ch['question']['zh_hant']='{channel} {channel}'
    if change=='missing_slot':
        ch['question']['zh_hant']='需要幫您整理嗎？'
    with pytest.raises(ValueError):
        compile_catalog_release(cfg,graph,trial=True)


def test_full_loop_projects_current_contact_permissions_and_delivers_one_confirmed_question(env):
    import asyncio
    from beta.db import Job
    from beta.catalog_runtime import reception
    factory,_=env
    snap=snapshot()
    with factory() as db:
        db.get(Record,'r').payload=snap
        db.commit()

    offered=[]
    class Advisor:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*args,**kwargs):
            props=next(t['function']['parameters']['properties'] for t in tools if t['function']['name']=='present')
            offered.append((props.get('invitation',{}).get('enum'),'contact_choices' in system))
            if len(offered)==1:
                args={'kind':'consultation','customer_message':'Would an outline help?',
                      'display_language':'en','invitation':'line'}
                yield {'type':'tool','id':'send','name':'present','arguments':json.dumps(args)}
            else:
                yield {'type':'text','text':'We can keep chatting here.'}
    asyncio.run(reception(factory,'j',Advisor))
    with factory() as db:
        message,=messages(db)
        assert message.payload['asked_for']==['channel']
        assert message.payload['content']=='Would an outline help?\nEnglish LINE?'
        s=db.get(Record,'s');s.revision+=1
        put(db,'message',{'role':'user','content':'We can keep talking here.'},owner='s')
        db.add(Job(id='next',owner='s',kind='reply',status='running',payload={'revision':s.revision},dedup_key='next'))
        db.commit()
    asyncio.run(reception(factory,'next',Advisor))
    assert offered==[(['line'],True),(None,False)]
    assert release_tool_contracts(snap)==snap['tool_contracts']


def test_same_turn_decline_withdraws_the_option_in_the_next_model_request(env):
    import asyncio
    from beta.catalog_runtime import reception
    factory,_=env
    snap=snapshot()
    with factory() as db:
        db.get(Record,'r').payload=snap
        db.get(Record,'u').payload={'role':'user','content':'Please chat here only.'}
        db.commit()
    offers=[]
    class Advisor:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*a,**kwargs):
            props=next(t['function']['parameters']['properties'] for t in tools if t['function']['name']=='present')
            offers.append(('invitation' in props,'contact_choices' in system))
            if len(offers)==1:
                args={'field':'channel_preference','value':'current_platform',
                      'quote':'Please chat here only.','source_id':'u'}
                yield {'type':'tool','id':'preference','name':'update_communication','arguments':json.dumps(args)}
            else:
                yield {'type':'text','text':'Of course.'}
    asyncio.run(reception(factory,'j',Advisor))
    assert offers==[(True,True),(False,False)]
    with factory() as db:
        assert not invitation_context(db,'s')['recorded_contact_invitations']


def test_advisor_is_free_to_discuss_after_a_contact_receipt():
    from beta.advisor_delivery import exchange_record
    methods = [dict(name='consultation',optional_judgment='Help on this platform',
                    coaching_example=dict(if_relevant='Wants a pause',possible_tone='Just wait',contrast='Answer new questions'))]
    focus = {'next_exchange':{'guest_event':'q','first_offer_available':False,
                              'optional_example_only':methods[0]['coaching_example']}}
    exchange_record(focus,methods)
    assert 'Just wait' not in str([methods,focus])
    assert methods[0]['conditional_practice']['otherwise']=='Answer new questions'
    assert focus['next_exchange']['first_offer_available'] is False


def test_exact_product_and_mode_bind_quote_answers():
    from beta.advisor_delivery import quote_answers
    snap=snapshot()
    assert not quote_answers(snap,'sales','missing')
    assert not quote_answers(snap,'platform','r')
    a=quote_answers(snap,'sales','r')
    assert a['present']=={'kind':'reply','ids':['r']}
    assert list(a['reply_fields'])==['answer.offer']
    snap['config']['delivery_choices']['answers']['offer']['public_digest']='b'*64
    assert not quote_answers(snap,'sales','r')


def test_missing_local_start_does_not_require_guessing_a_product(env):
    factory,_=env
    call=dict(kind='reply',reply_fields=['local_start_needed'],display_language='zh',chinese_script='Hans')
    with pytest.raises(ValueError):
        DeliveryPresent(**call,invitation='line')
    with factory() as db:
        e=agent(db,snapshot())
        rec=db.get(Record,'t')
        assert e.execute('present',call,'before')['status']=='insufficient_data'
        rec.payload={**rec.payload,'duration':{'state':'known','value':{'scope':'local_itinerary','days':5},
            'evidence':[{'source_kind':'customer_event','source_id':'u','quote':'5 days'}]}}
        db.flush()
        assert e.execute('present',call,'now')['status']=='success'
        msg,=messages(db)
        assert '5' in msg.payload['content'] and 'product_id' not in msg.payload['source_receipt']
        rec.payload={**rec.payload,'dates':{'arrival':{'state':'known','value':{'meaning':'local_service'}}}}
        db.flush()
        assert e.execute('present',call,'corrected')['status']=='insufficient_data'


def test_observe_actual_loaded_practice_without_counting_rehearsed_text_as_guest_output():
    from scripts.advisor_coaching_coverage import checked_input
    sample = {'mode':'sales','situation':'guest considering','occasion':'quoted',
              'includes_invitation':True, 'help':'offer to share', 'contrast':'allow a pause'}
    snap={'config':{'delivery_choices':{'channels':{}},'advisor_examples':[sample]}}
    practice={'only_if':sample['situation'],'opportunity':sample['help'],'otherwise':sample['contrast']}
    method={'name':'contact','method_id':'contact','conditional_practice':practice}
    def request():
        return {'model':'deepseek-flash','messages':[{'role':'system','content':
            'role\nActive configured methods\n'+json.dumps([method])+'\nRuntime context (data,'}]}
    assert checked_input(request(),snap)['conditional_only']
    practice['only_if']='guess from the itinerary'
    with pytest.raises(ValueError,match='Unverified'):
        checked_input(request(),snap)


def test_provider_has_distinct_speech_and_delivery_fields_and_no_new_permission():
    from beta.advisor_delivery import visible_contracts, execution_call
    snap=snapshot()
    tools=release_tool_contracts(snap)
    original=deepcopy(tools)
    def active(context):
        return visible_contracts(tools,snap['config'],'sales',context)
    def props(specs,name):
        return next(t['function']['parameters']['properties'] for t in specs if t['function']['name']==name)
    opened=active({})
    assert 'customer_message' not in props(opened,'present')
    assert 'quote_source_id' not in props(opened,'consult_guest')
    assert 'calendar_source_id' not in props(opened,'consult_guest')
    a={'customer_message':'Shall I send a copy?', 'invitation':'line'}
    assert execution_call('consult_guest',a,opened)==('present',{'kind':'consultation',**a})
    blocked=active({'recorded_contact_invitations':[{'message_id':'a'}]})
    for invalid in [a,{'customer_message':'test','kind':'quote'}]:
        with pytest.raises(ValueError):
            execution_call('consult_guest',invalid,blocked)
    assert tools==original
    assert not visible_contracts([],snap['config'],'sales',{})


def test_consult_guest_uses_the_regular_contact_receipt(env):
    import asyncio
    from beta.catalog_runtime import reception
    factory,_=env
    snap=snapshot()
    with factory() as db:
        db.get(Record,'r').payload=snap
        db.commit()
    class Advisor:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*a,**kwargs):
            assert 'consult_guest' in {t['function']['name'] for t in tools}
            yield {'type':'tool','id':'one','name':'consult_guest','arguments':json.dumps(
                {'customer_message':'I can put the pictures together.', 'invitation':'line',
                 'display_language':'en'})}
    asyncio.run(reception(factory,'j',Advisor))
    with factory() as db:
        reply,=messages(db)
        assert reply.payload['content']=='I can put the pictures together.\nEnglish LINE?'
        assert reply.payload['asked_for']==['channel']


def test_selection_of_skill_does_not_supply_evidence_or_duplicate_the_method():
    from test_advisor_dialogue import requested
    cfg,graph=setup()
    sample=next(x for x in cfg['advisor_examples'] if x['occasion']=='quoted')
    sample['after_fields']=['party_size']
    snap=compile_catalog_release(cfg,graph,trial=True)
    ctx=requested(snap,situation())
    ctx['retrieved_evidence']['sources'][0]['arguments']['entity_ids']=['r']
    body=system_text(snap,'sales',ctx)
    active=json.loads(body.split('\nRuntime context (data,')[0].splitlines()[-1])
    assert len([m for m in active if m['name']=='contact'])==1
    assert sample['situation'] not in body
    ctx['current_turn_actions'].append(dict(tool='update_trip',arguments={'field':'party_size','state':'known'}))
    assert sample['situation'] in system_text(snap,'sales',ctx)


def test_transit_check_reuses_only_the_prior_outward_premise():
    from beta.advisor_delivery import advise
    from beta.source_reply import simplified
    snap=snapshot()
    prior=dict(assumed_departure='2027-02-05',assumed_hours=35,message_id='m')
    focus={'transport_and_stay':{'last_outbound_display':prior}}
    advise(snap,'sales',{}, {},focus)
    offer=focus['transport_and_stay']['if_checking_that_arrival']
    assert offer['calculate_dates']==dict(start='2027-02-05',transit_hours=35)
    assert simplified(snap,'sales',{'chinese_script':'Hans'})
    assert not simplified(snap,'sales',{'chinese_script':'Hant'})


def test_chinese_script_does_not_leak_into_catalog_introduction(env):
    factory,_=env
    with factory() as db:
        e=agent(db,snapshot())
        call=dict(kind='introduction',ids=['r'],display_language='zh',chinese_script='Hant')
        result=e.execute('present',call,'intro')
        assert result['status']=='success',result


def test_unpriced_child_gap_keeps_the_affected_person_in_the_answer():
    from beta.source_reply import fare_text
    gap={'missing':['child_price']}
    assert 'child' in fare_text(gap,True)
    assert '孩子' in fare_text(gap,False,True)
    assert '孩子' in fare_text(gap,False,False)
    assert '孩子' not in fare_text({'missing':['applicable_retail_price']},False)


def test_completed_material_and_pending_work_are_independent():
    snap=snapshot()
    ctx=situation()
    ctx['unfinished_help']=[dict(task_id='pending',status='pending',source_id='guest')]
    assert 'share_help_if_relevant' in system_text(snap,'sales',ctx)
    for key,value in [('recorded_contact_invitations',[{'source_revision':2}]),
                      ('recent_quote_displays',[]),('recorded_introductions',[]),
                      ('_invitation_permission',{'blocked':True})]:
        assert 'share_help_if_relevant' not in system_text(snap,'sales',{**ctx,key:value})
    assert 'share_help_if_relevant' not in system_text(snap,'platform',ctx)


def test_receipt_script_is_not_a_business_parameter():
    for kind,args in [('contact_receipt',{}),('work_status',{'work_id':'q'})]:
        DeliveryPresent(kind=kind,display_language='zh',chinese_script='Hant',**args)
        with pytest.raises(ValueError):
            DeliveryPresent(kind=kind,display_language='zh',chinese_script='Hant',ids=['r'],**args)
