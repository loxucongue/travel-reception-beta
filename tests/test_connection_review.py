"""Exercise recommendations, actual displayed content and receipts, not response style."""
from copy import deepcopy
import pytest
from sqlalchemy import select
from beta.advisor_context import service_evidence, calendar_options
from beta.db import Record, put
from beta.connection_review import suggested_connection
from test_catalog_execution import context, execute


def event(ctx, mode, n, rev, words=None, state='known', relation='approximate', place=''):
    words=words or f'2027-01-{n:02} {mode}'
    with ctx[0]() as db:
        put(db,'message',{'role':'user','content':words},owner='session',id=mode)
        db.get(Record,'session').revision=rev
        db.commit()
    result=execute(ctx,'update_trip',dict(field='dates',topic=mode,state=state,
        source_id=mode,quote=words,date_choices=dict(meaning=mode,relation=relation,place=place,
        alternatives=[dict(year=2027,month=1,day=n)])),mode+'-write')
    assert result['status']=='success',result


def request(ctx, asked=None):
    ctx[1]['config']['connection_review']=True
    ctx[1]['config']['tools'].append('calculate_dates')
    args=dict(start='2027-01-05',transit_hours=40)
    result=execute(ctx,'calculate_dates',args,'estimate')
    with ctx[0]() as db:
        trip=db.get(Record,'trip').payload
    focus=dict(progress=dict(trigger='guest_message',already_asked=asked or {}))
    service=service_evidence('calculate_dates',args,result,trip,focus)
    choices=calendar_options(result,service,focus,True,connection_review=True)['outbound_only']
    return choices,trip


@pytest.mark.parametrize('lang,hans,word',[('zh',False,'這一程'),('zh',True,'这一程'),('en',False,'arriving earlier')])
def test_customer_dates_both_checked_and_one_visible_message(context,lang,hans,word):
    event(context,'arrival',6,2,'原定6/1/2027抵達北京機場')
    event(context,'departure',5,6,'可以5/1從北京西到拉薩')
    event(context,'return',14,6,'最晚14/1回吧',relation='not_after')
    if hans:
        context[1]['config']['modes']['platform']['chinese_script']='Hans'
    choices,trip=request(context)
    assert choices['endpoint_unverified'] and choices['confirmed_return'] is choices['spare_days'] is None
    choice=choices['if_arrival_must_precede_departure']
    assert choice['previous_arrival']['date']=='2027-01-06'
    assert choice['possible_departure']['date']=='2027-01-05'
    assert choices['if_asking_about_return']['presentation']['asked_for']==['return_endpoint']
    args={**choice['presentation'],'display_language':lang}
    receipt=execute(context,'present',args,'shown')
    assert receipt['turn_complete'] and receipt['estimate_only']
    assert execute(context,'present',args,'shown')==receipt
    with context[0]() as db:
        replies=[m for m in db.scalars(select(Record).where(Record.kind=='message')) if m.payload['role']=='assistant']
        one,=replies
        msg=one.payload
        assert msg['asked_for']==['dates']
        assert msg['source_receipt']['chronology_check']==suggested_connection(trip,'2027-01-05')
        assert word in msg['content'] and '2027-01-07' in msg['content']
        assert '2027-01-14' not in msg['content'] and '2027-01-08' not in msg['content']
        assert '北京' not in msg['content']  # no free-text interpolation
        assert trip==db.get(Record,'trip').payload


@pytest.mark.parametrize('arrival,rev,state',[(3,2,'known'),(5,2,'known'),(6,6,'known'),(6,7,'known'),(6,2,'inferred')])
def test_similar_dates_do_not_establish_a_previous_connection(context,arrival,rev,state):
    event(context,'arrival',arrival,rev,state=state)
    event(context,'departure',5,6)
    choices,trip=request(context)
    assert 'if_arrival_must_precede_departure' not in choices
    assert 'if_asking_about_return' not in choices
    result=execute(context,'present',dict(choices['presentation'],asked_for=['dates']),'bad')
    assert result['reason']=='earlier_arrival_not_sourced'
    with context[0]() as db:
        assert all(x.payload['role']=='user' for x in db.scalars(select(Record).where(Record.kind=='message')))


def test_review_never_accepts_changed_or_foreign_sources(context):
    event(context,'arrival',6,2)
    event(context,'departure',5,6)
    choices,_=request(context)
    args=choices['if_arrival_must_precede_departure']['presentation']
    with context[0]() as db:
        db.get(Record,'arrival').owner='other'
        db.commit()
    assert execute(context,'present',args,'foreign')['reason']=='earlier_arrival_not_sourced'
    with context[0]() as db:
        r=db.get(Record,'arrival')
        r.owner='session'
        r.payload={**r.payload,'content':'different date'}
        db.commit()
    assert execute(context,'present',args,'changed')['reason']=='earlier_arrival_not_sourced'
    event(context,'return',14,7)
    assert execute(context,'present',args,'stale')['reason']=='calendar_context_changed'


def test_ask_return_without_committing_destination(context):
    event(context,'return',14,2,'最晚14/1回吧',relation='not_after')
    options,prior=request(context)
    choice=options['if_asking_about_return']
    shown=execute(context,'present',dict(choice['presentation'],display_language='en'),'show')
    with context[0]() as db:
        message=db.get(Record,shown['message_id']).payload
        assert message['asked_for']==['return_endpoint'] and message['content'].count('?')==1
        assert prior==db.get(Record,'trip').payload


@pytest.mark.parametrize('known_place',[True,False])
def test_no_return_offer_if_already_asked_or_scoped(context,known_place):
    event(context,'return',14,2,'最晚14/1回吉隆坡' if known_place else '最晚14/1回吧',
          relation='not_after',place='吉隆坡' if known_place else '')
    options,_=request(context,{} if known_place else {'return_endpoint':1})
    assert 'if_asking_about_return' not in options
    assert 'asked_for' not in options['presentation']
    shown=execute(context,'present',dict(options['presentation'],invitation='Your number?'),'extra')
    assert shown['reason']=='external_contact_invitation_disabled'
    context[1]['config']['modes']['platform']['proactive_contact']=True
    shown=execute(context,'present',dict(options['presentation'],invitation='Your number?'),'open')
    assert shown['reason']=='estimate_only'


def test_unproved_event_or_mixed_alternatives_fail_closed(context):
    event(context,'arrival',6,2)
    event(context,'departure',5,6)
    _,trip=request(context)
    for replacement in [{} ,{'year':2027,'month':1,'day':True},{'year':2027,'month':2,'day':29}]:
        changed=deepcopy(trip)
        changed['dates']['arrival']['value']['alternatives']=[replacement]
        assert not suggested_connection(changed,'2027-01-05')
    other=deepcopy(trip)
    other['dates']['arrival']['evidence'][0]['source_kind']='business_document'
    assert not suggested_connection(other,'2027-01-05')
    uncertain=deepcopy(trip)
    uncertain['dates']['arrival']['value']['alternatives']*=2
    assert not suggested_connection(uncertain,'2027-01-05')


def test_no_clarification_without_release_capability(context):
    event(context,'arrival',6,2)
    event(context,'departure',5,6)
    choices,_=request(context)
    context[1]['config'].pop('connection_review')
    q=choices['if_arrival_must_precede_departure']['presentation']
    assert execute(context,'present',q,'not-enabled')['reason']=='estimate_only'
    assert execute(context,'present',choices['presentation'],'plain')['turn_complete']


def test_tool_guidance_and_execution_permission_frozen_together():
    from beta.catalog_release import default_configuration, compile_catalog_release, release_tool_contracts
    cfg=default_configuration('catalog')
    cfg['tools']=sorted(set(cfg['tools']+['present','calculate_dates']))
    base=compile_catalog_release(cfg,{},trial=True)
    assert 'connection_review' not in base['config']
    newer=compile_catalog_release(dict(cfg,connection_review=True),{},trial=True)
    assert newer['digest']!=base['digest']
    diffs=[b['function']['name'] for a,b in zip(release_tool_contracts(base),release_tool_contracts(newer)) if a!=b]
    assert set(diffs)=={'calculate_dates','present','update_trip'}
    newer['config'].pop('connection_review')
    with pytest.raises(ValueError,match='Tool contracts'):
        release_tool_contracts(newer)
    with pytest.raises(ValueError,match='requires dates'):
        compile_catalog_release(dict(cfg,tools=['present'],connection_review=True),{},trial=True)


def test_earlier_question_carries_an_exact_pair_without_suppressing_a_later_change(context):
    from beta.advisor_context import progress
    event(context,'arrival',6,2)
    event(context,'departure',5,6)
    choices,trip=request(context)
    args=choices['if_arrival_must_precede_departure']['presentation']
    seen=execute(context,'present',args,'visible')
    with context[0]() as db:
        record=db.get(Record,seen['message_id'])
        focus={'progress':progress([record],False)}
    result=dict(status='success',operation='transit_estimate',assumed_departure='2027-01-05',calendar_record_id='a')
    view=service_evidence('calculate_dates',{},result,trip,focus)
    assert 'arrival_to_check' not in view
    # A different correction deserves fresh consideration.
    changed=deepcopy(trip)
    changed['dates']['departure']['evidence'][0]['source_id']='new-event'
    next_view=service_evidence('calculate_dates',{},result,changed,focus)
    assert 'arrival_to_check' in next_view
