import asyncio
import json

import pytest
from sqlalchemy import select

from beta.catalog_runtime import reception
from beta.db import Job, Record
from beta.presentation_context import model_tool_result
from test_boundaries import env,client,create_session
from test_catalog_execution import context,execute


def test_direct_text_fields_are_discoverable_and_distinct_from_card_dimensions():
    from beta.catalog_actions import Present
    choices=Present.model_json_schema()['properties']['reply_fields']['items']['enum']
    assert set(choices)=={'start_place','end_place','duration_days','included','excluded','room_supplement','tip','stay_pattern'}
    Present.model_validate(dict(kind='reply',ids=['r'],reply_fields=['tip']))
    Present.model_validate(dict(kind='recommendation',ids=['r'],dimensions=['group_terms']))
    for args in (dict(kind='reply',ids=['r'],dimensions=['group_terms']),
                 dict(kind='reply',ids=['r'],reply_fields=['group_terms']),
                 dict(kind='introduction',ids=['r'],reply_fields=['tip']),
                 dict(kind='reply',calendar_source_id='day-count',reply_fields=['tip'])):
        with pytest.raises(ValueError):
            Present.model_validate(args)


@pytest.mark.parametrize('change',['revision','dates','release','owner','disabled'])
def test_stale_calendar_and_wrong_sources_do_not_write(context,change):
    factory,snapshot=context
    snapshot['config']['tools'].append('calculate_dates')
    result=execute(context,'calculate_dates',{'start':'2027-01-07','end':'2027-01-14'},'count')
    view=model_tool_result('calculate_dates',{},result)
    assert '含頭尾是 8 天' in view['automatic_text_preview']['zh']
    assert 'presentation_arguments' not in model_tool_result('calculate_dates',{},result,presentation_enabled=False)
    with factory() as db:
        if change=='revision':db.get(Record,'session').revision+=1
        if change=='dates':
            trip=db.get(Record,'trip')
            trip.payload={**trip.payload,'dates':{'changed':{}}}
        if change=='release':snapshot['digest']='changed'
        if change=='owner':db.get(Record,'count').owner='other'
        if change=='disabled':snapshot['config']['tools'].remove('calculate_dates')
        db.commit()
    assert execute(context,'present',view['presentation_arguments'],'reply')['status']=='not_applicable'
    with factory() as db:
        assert not db.scalar(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant'))


def test_calendar_is_terminal_in_the_real_loop(env):
    c=client(env)
    _,_,s=create_session(c)
    job_id=c.post('/api/sessions/'+s['id']+'/messages',json={
        'content':'From the 7th through the 14th?', 'request_id':'calendar-reply'}).json()['job_id']
    with env[1]() as db:
        db.get(Job,job_id).status='running'
        db.commit()

    class Fake:
        calls=0
        def __init__(self,profile):pass
        async def stream(self,system,messages,tools,max_tokens,timeout):
            Fake.calls+=1
            if Fake.calls==1:
                yield {'type':'tool','id':'first','name':'calculate_dates',
                       'arguments':json.dumps({'start':'2027-01-07','end':'2027-01-14'})}
            else:
                args=json.loads(messages[-1]['content'])['presentation_arguments']
                yield {'type':'tool','id':'second','name':'present',
                       'arguments':json.dumps({**args,'display_language':'en','follow_up':'When must you be home?'})}
    asyncio.run(reception(env[1],job_id,Fake))
    with env[1]() as db:
        job=db.get(Job,job_id)
        assert job.status=='completed' and Fake.calls==2
        assert job.result['action']=='sourced_reply' and not job.result['sent']
        msg=db.get(Record,job.result['message_id']).payload
        assert '8 calendar days' in msg['content'] and msg['content'].endswith('When must you be home?')
        assert msg['source_receipt']['calendar_source_id']
        assert not db.scalar(select(Record).where(Record.kind=='contact_invitation'))


def record_local_event(context,meaning='local_service',day=7):
    from beta.db import put
    source=f'{meaning}-{day}'
    words=f'2027-01-{day:02} {meaning}'
    with context[0]() as db:
        put(db,'message',{'role':'user','content':words},owner='session',id=source)
        db.commit()
    return execute(context,'update_trip',dict(field='dates',topic='local',state='known',
        source_id=source,quote=words,date_choices=dict(meaning=meaning,
        alternatives=[dict(year=2027,month=1,day=day)])),source+'-write')


@pytest.mark.parametrize('meaning,day',[('departure',6),('return',6),('arrival',6),('arrival',7),('local_service',7)])
def test_no_sourced_local_start_from_other_event_or_wrong_date(context,meaning,day):
    context[1]['config']['tools'].append('calculate_dates')
    record_local_event(context,meaning,day)
    params=dict(start='2027-01-06',local_days=5)
    result=execute(context,'calculate_dates',params,'math')
    assert result['status']=='success'
    for key,args in [('inline',dict(local_span=params)),('source',dict(calendar_source_id='math'))]:
        failure=execute(context,'present',dict(kind='reply',**args),key)
        assert failure['status']=='insufficient_data' and failure['reason']=='local_start_not_sourced'
    with context[0]() as db:
        assert not db.scalar(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant'))


def test_local_span_is_a_single_conditional_message_and_needs_calendar_permission(context):
    params={'start':'2027-01-07','local_days':5}
    args=dict(kind='reply',local_span=params,display_language='en')
    assert execute(context,'present',args,'blocked')['status']=='not_applicable'
    record_local_event(context)
    context[1]['config']['tools'].append('calculate_dates')
    first=execute(context,'present',args,'direct')
    assert first['turn_complete'] and first['local_span']==dict(params,end='2027-01-11')
    assert first['local_start_sources']==[dict(topic='local',state='known',source_id='local_service-7')]
    assert execute(context,'present',args,'direct')==first
    with context[0]() as db:
        msg=db.get(Record,first['message_id']).payload
        # The service clock ends on day five. This receipt can attest only
        # to a conditional local span, with no decision about return travel.
        assert msg['content']=='If day one is 2027-01-07, the 5-day local itinerary ends on 2027-01-11.'
        assert msg['source_receipt']['local_span']==first['local_span']


def test_local_span_rejects_mixed_sources_and_extra_claims():
    from beta.catalog_actions import Present
    for extra in [dict(ids=['r']),dict(quote_source_id='q'),dict(calendar_source_id='c'),
                  dict(kind='consultation'),dict(customer_message='Guaranteed.'),dict(follow_up='No rush.')]:
        with pytest.raises(ValueError):
            Present.model_validate({'kind':'reply','local_span':{'start':'2027-01-07','local_days':5},**extra})


def test_local_calendar_message_uses_exact_preview_and_tracks_changes(context):
    record_local_event(context)
    context[1]['config']['tools'].append('calculate_dates')
    params={'start':'2027-01-07','local_days':5}
    result=execute(context,'calculate_dates',params,'local')
    view=model_tool_result('calculate_dates',params,result)
    assert view['scope_of_result']['assumptions_from_caller']==params
    preview=view['automatic_text_preview']
    assert '2027-01-11' in preview['en'] and '2027-01-11' in preview['zh']
    args=view['presentation_arguments']
    receipt=execute(context,'present',args,'local-reply')
    with context[0]() as db:
        msg=db.get(Record,receipt['message_id']).payload
        assert msg['content']==preview['zh']
        assert msg['source_receipt']['calendar_source_id']=='local'
    assert execute(context,'present',args,'local-reply')==receipt
    record_local_event(context,day=8)
    assert execute(context,'present',args,'stale-interval')['reason']=='calendar_context_changed'


def test_local_dates_have_one_bound_question_and_no_unverified_extra_claim(context):
    record_local_event(context)
    context[1]['config']['tools'].append('calculate_dates')
    execute(context,'calculate_dates',dict(start='2027-01-07',local_days=5),'math')
    base=dict(kind='reply',calendar_source_id='math',display_language='en')
    for key,extra in [('a',dict(follow_up='Plenty of time. Another day?')),
                      ('b',dict(asked_for=['duration'])),('c',dict(invitation='Contact me.'))]:
        assert execute(context,'present',{**base,**extra},key)['status']=='not_applicable'
    action=dict(base,asked_for=['return_endpoint'])
    receipt=execute(context,'present',action,'bound')
    assert receipt==execute(context,'present',action,'bound')
    with context[0]() as db:
        msg=db.get(Record,receipt['message_id']).payload
        assert msg['asked_for']==['return_endpoint']
        assert msg['source_receipt']['calendar_question']=='return_endpoint'
        assert '2027-01-11' in msg['content'] and msg['content'].count('?')==1


@pytest.mark.parametrize('inline',[True,False])
@pytest.mark.parametrize('topic,question',[('dates','Will you be arriving in the city earlier to catch the train?'),
                                           ('party_size','How many people will be travelling?')])
def test_ask_without_losing_conditional_reply(context,inline,topic,question):
    record_local_event(context)
    context[1]['config']['tools'].append('calculate_dates')
    span=dict(start='2027-01-07',local_days=5)
    execute(context,'calculate_dates',span,'math')
    source={'local_span':span} if inline else {'calendar_source_id':'math'}
    args=dict(kind='reply',display_language='en',asked_for=[topic],follow_up=question,**source)
    receipt=execute(context,'present',args,'question')
    with context[0]() as db:
        msg=db.get(Record,receipt['message_id']).payload
        assert msg['asked_for']==[topic] and msg['source_receipt']['clarification_topic']==topic
        assert '2027-01-11' in msg['content'] and msg['content'].endswith(question)


def test_missing_arrival_has_action_without_hypothetical_dates(context):
    from beta.advisor_context import calendar_options
    context[1]['config']['tools'].append('calculate_dates')
    span=dict(start='2027-01-07',local_days=5)
    raw=execute(context,'calculate_dates',span,'math')
    view=model_tool_result('calculate_dates',span,raw,missing_local_start=True)
    assert view['itinerary_status']=='missing_arrival_evidence' and view['status']=='insufficient_data'
    assert view['model_proposal_only']=={'local_days':5} and 'requested_local_days' not in view
    assert '2027-01-' not in str(view) and 'presentation_arguments' not in view
    assert raw['end']=='2027-01-11' and 'presentation_arguments' in model_tool_result('calculate_dates',span,raw)
    action=calendar_options(view,{'presentation_gap':'missing'},dict(progress=dict(trigger='guest_message')),True)
    args=dict(action['explain_missing_connections'],display_language='en',asked_for=['return_endpoint'])
    receipt=execute(context,'present',args,'missing')
    with context[0]() as db:
        msg=db.get(Record,receipt['message_id']).payload
        assert receipt['timing_requirements_only'] and 'local_start_sources' not in receipt
        assert 'arrival time' in msg['content'] and '2027' not in msg['content']
        assert msg['asked_for']==['return_endpoint']
    execute(context,'calculate_dates',dict(start='2027-01-07',offset_days=2),'shift')
    assert execute(context,'present',dict(args,calendar_source_id='shift'),'wrong')['reason']=='local_calculation_required'
    record_local_event(context,day=8)
    assert execute(context,'present',args,'stale')['reason']=='calendar_context_changed'


def test_forward_shift_uses_same_receipt_as_end_date(context):
    context[1]['config']['tools'].append('calculate_dates')
    result=execute(context,'calculate_dates',{'start':'2027-01-07','offset_days':7},'shift')
    args=model_tool_result('calculate_dates',{},result)['presentation_arguments']
    assert args=={'kind':'reply','calendar_source_id':'shift'}
    receipt=execute(context,'present',args,'publish')
    with context[0]() as db:
        content=db.get(Record,receipt['message_id']).payload['content']
        assert '2027-01-14' in content and '8 天' in content
    assert execute(context,'present',args,'publish')==receipt
    backwards=execute(context,'calculate_dates',{'start':'2027-01-07','offset_days':-7},'back')
    assert 'calendar_record_id' not in backwards


def test_public_text_approval_is_bound_to_mode_language_and_qualifiers():
    from beta.source_reply import approved_coverage
    from beta.config import digest
    fact={'key':'included','id':'inc','value':'早餐','qualifying_facts':[{'value':'條款甲'}]}
    item={'id':'tour','facts':[fact]}
    cfg={'direct_text_approvals':[dict(mode='sales',product_id='tour',fact_id='inc',
                                      language='zh',public_digest=digest(fact))]}
    assert approved_coverage(cfg,'sales',item,'zh')=={'included':fact}
    assert not approved_coverage(cfg,'sales',item,'en')
    assert not approved_coverage(cfg,'platform',item,'zh')
    assert not approved_coverage(cfg,'sales',{**item,'id':'other'},'zh')
    assert not approved_coverage(cfg,'sales',{**item,'facts':[fact,fact]},'zh')
    fact['qualifying_facts'][0]['value']='條款乙'
    assert not approved_coverage(cfg,'sales',item,'zh')


def test_overnights_missing_schedule_and_disabled_access_do_not_write(context):
    factory,snapshot=context
    args=dict(kind='reply',ids=['a'],reply_fields=['stay_pattern'])
    result=execute(context,'present',args,'missing')
    assert result['status']=='insufficient_data' and result['reason']=='overnight_span_unconfirmed'
    snapshot['config']['tools'].remove('read_catalog')
    assert execute(context,'present',args,'disabled')['reason']=='tool_permission_denied'
    with factory() as db:
        assert not db.scalar(select(Record).where(Record.kind=='message',Record.payload['role'].as_string()=='assistant'))


def test_specific_product_coverage_and_missing_terms(context):
    from beta.catalog_service import CatalogService
    from beta.config import digest
    factory,snapshot=context
    item=snapshot['catalog']['entities'][0]
    item['facts']=[dict(id='food',key='included',value='早餐',status='approved',audience='customer',
                        evidence=item['evidence'])]
    public=CatalogService(snapshot['catalog'],mode='platform').entities[item['id']]['facts'][0]
    args=dict(kind='reply',ids=[item['id']],reply_fields=['included','tip','room_supplement'])
    assert execute(context,'present',args,'before')['reason']=='no_approved_standalone_text'
    snapshot['config']['direct_text_approvals']=[dict(mode='platform',product_id=item['id'],language='zh',
        fact_id='food',public_digest=digest(public))]
    result=execute(context,'present',args,'after')
    assert result['fields']['tip']=={'term_ids':[],'amount_due':None}
    assert result['fields']['room_supplement']['amount_due'] is None
    with factory() as db:
        content=db.get(Record,result['message_id']).payload['content']
        assert '早餐' in content and len(content.splitlines())==3
    item['facts'][0]['value']='新條款'
    assert execute(context,'present',args,'stale')['reason']=='no_approved_standalone_text'
