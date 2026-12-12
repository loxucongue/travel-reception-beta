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
