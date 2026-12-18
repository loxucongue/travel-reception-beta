"""Run the actual conversation loop with controlled model requests."""
import asyncio
from copy import deepcopy
import json

from beta import turn_brief
from beta.advisor_delivery import visible_contracts
from beta.catalog_release import release_tool_contracts
from beta.catalog_runtime import reception
from beta.db import Record
from test_advisor_execution_receipts import env
from test_guided_delivery import snapshot, records
from test_advisor_delivery import messages


def test_schema_projection_keeps_permitted_fields_and_scopes_planning():
    snap=snapshot()
    cfg=deepcopy(snap['config'])
    cfg['skills']['planning']={}
    offered=visible_contracts(release_tool_contracts(snap),cfg,'sales',{})
    original=deepcopy(offered)
    def by_name(ctx):
        return {t['function']['name']:t['function'] for t in turn_brief.tool_menu(offered,cfg,ctx)}
    menu=by_name({})
    assert set(menu).isdisjoint(turn_brief.PLAN_ACTIONS)
    assert 'introduction' not in menu['present']['parameters']['properties']['kind']['enum']
    assert 'customer_message' not in menu['show_introduction']['parameters']['properties']
    assert 'show_introduction' not in by_name({'human_control':{'owner':'advisor'}})
    read=dict(tool='load_skill',arguments={'name':'planning'},result={'status':'success'},requested_now=True)
    opened=by_name({'retrieved_evidence':{'sources':[read]}})
    all_actions={t['function']['name'] for t in offered}
    assert turn_brief.PLAN_ACTIONS & all_actions and set(opened) == all_actions | {'show_introduction'}
    assert offered==original
    assert turn_brief.decode_action('show_introduction',{},[])[2]['reason']=='action_not_open'
    assert turn_brief.decode_action('check_plan',{},turn_brief.tool_menu(offered,cfg,{}))[2]['reason']=='action_not_open'


def test_real_loop_waits_for_introduction_receipt_on_failure(env):
    sessions,_=env
    snap=snapshot()
    with sessions() as db:
        db.get(Record,'r').payload=snap
        db.commit()
    rounds=[]
    class Advisor:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*args,**kwargs):
            rounds.append((system,deepcopy(messages)))
            assert 'show_introduction' in {spec['function']['name'] for spec in tools}
            def call(name, **params):
                return dict(type='tool',name=name,id=f'{name}-{len(rounds)}',arguments=json.dumps(params))
            if len(rounds)==1:
                yield call('show_introduction',ids=['r'],display_language='zh',follow_up='Not allowed')
                yield call('consult_guest',customer_message='You have seen the photos.')
            elif len(rounds)==2:
                yield call('show_introduction',ids=['r'],display_language='zh')
            else:
                yield call('consult_guest',customer_message='哪一段想再了解一下？')

    asyncio.run(reception(sessions,'j',Advisor))
    with sessions() as db:
        tools=records(db,'tool')
        outcomes=[r.payload['result'] for r in tools]
        assert {r.get('reason') for r in outcomes} >= {'use_introduction_fields','review_failed_display'}
        assert len([r for r in outcomes if r.get('complete') and r.get('presentation_id')])==1
        actual=[m.payload['content'] for m in messages(db)]
        assert 'You have seen the photos.' not in actual
        assert '哪一段想再了解一下？' in actual
    assert len(rounds)==3
    assert '"display":"not_shown"' in rounds[1][0]
    assert '"display":"complete"' in rounds[2][0]
    assert rounds[2][1][-2]['tool_calls'][0]['function']['name']=='show_introduction'


def test_guided_view_only_edits_program_descriptions():
    guest='present(kind=introduction)'
    raw={'items':[{'coverage':'Index only. use '+guest,'facts':[{'value':guest}]}]}
    projected=turn_brief.result_brief('read_catalog',raw)
    assert projected['items'][0]['coverage'].endswith('show_introduction')
    assert raw['items'][0]['coverage'].endswith(guest)
    assert projected['items'][0]['facts'][0]['value']==guest


def test_successful_planning_read_opens_actions_only_in_the_current_turn(env):
    sessions,_=env
    snap=snapshot()
    with sessions() as db:
        db.get(Record,'r').payload=snap
        db.commit()
    menus=[]
    class Planner:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*args,**kwargs):
            menus.append({spec['function']['name'] for spec in tools})
            if len(menus)==1:
                yield dict(type='tool',name='load_skill',id='load',arguments='{"name":"planning"}')
            else:
                yield dict(type='text',text='Do your dates include the return journey?')
    asyncio.run(reception(sessions,'j',Planner))
    assert len(menus)==2 and menus[0].isdisjoint(turn_brief.PLAN_ACTIONS)
    assert menus[1] - menus[0] == set(snap['config']['tools']) & turn_brief.PLAN_ACTIONS
    history={'retrieved_evidence':{'sources':[dict(tool='load_skill',arguments={'name':'planning'},
                                                  result={'status':'success'},requested_now=False)]}}
    offered=visible_contracts(release_tool_contracts(snap),snap['config'],'sales',history)
    assert not {t['function']['name'] for t in turn_brief.tool_menu(offered,snap['config'],history)} & turn_brief.PLAN_ACTIONS


def test_sales_conditions_survive_fallback_without_stealing_another_product_budget():
    from beta.advisor_context import _commercial_boundary, _view_size
    group = dict(id='group',key='group_terms',value='2 minimum',qualifying_facts=[
        {'id':'details','key':'note','value':'Still a shared group'}])
    service = dict(id='service',key='service',value='shared')
    product={'kind':'route','facts':[group,service,dict(id='other',key='day',value='A walk')]}
    minimum=dict(id='one',facts=[])
    full=_commercial_boundary(product, minimum, 5000)
    assert full['facts']==[group,service]
    assert _commercial_boundary(product, minimum, _view_size(full)-1)==minimum
    assert minimum['facts']==[]


def test_trip_contract_and_active_comparison_match_the_actual_executor():
    snap=snapshot()
    methods=visible_contracts(release_tool_contracts(snap),snap['config'],'sales',{})
    def fields(specs, name):
        return next(item['function']['parameters']['properties'] for item in specs if item['function']['name']==name)
    result={'party_comparison':{'status':'success'},'presentation_arguments':{
        'kind':'reply','ids':['r'],'quote_source_id':'calc'}}
    comparison=turn_brief.comparison_choice(result)
    assert comparison==result['presentation_arguments']
    assert turn_brief.comparison_choice({'party_comparison':None}) is None
    options=turn_brief.tool_menu(methods,snap['config'],{},comparison=comparison)
    assert fields(options,'update_trip')==fields(methods,'update_trip')
    shown=fields(options,'present')
    assert not {'related_advice','follow_up','commitment'} & shown.keys()
    assert comparison.keys() <= shown.keys()
    assert 'reply_fields' in shown and 'commitment' in fields(options,'consult_guest')
    assert 'related_advice' in fields(turn_brief.tool_menu(methods,snap['config'],{}),'present')


def test_guest_receives_one_contact_question_from_one_source(env):
    from test_advisor_delivery import agent
    sessions,_=env
    snap=snapshot()
    methods=visible_contracts(release_tool_contracts(snap),snap['config'],'sales',{})
    menu=turn_brief.tool_menu(methods,snap['config'],{})
    speech=next(m['function'] for m in menu if m['function']['name']=='consult_guest')
    assert 'channel' not in speech['parameters']['properties']['asked_for']['items']['enum']
    with sessions() as db:
        execute=agent(db,snap).execute
        action=dict(kind='consultation',invitation='line',display_language='en')
        error=execute('present',dict(action,customer_message='Where can I reach you?',
                                     asked_for=['channel']),'two')
        assert error['reason']=='duplicate_contact_question'
        assert not records(db,'contact_invitation') and not messages(db)
        result=execute('present',dict(action,customer_message='I can send both itineraries.'),'one')
        assert result['status']=='success'
        assert len(records(db,'contact_invitation'))==1
        assert messages(db)[0].payload['content']=='I can send both itineraries.\nEnglish LINE?'


def test_verified_nights_remain_distinct_from_tour_days():
    from beta.advisor_context import attach_itinerary_anchors
    product={'id':'r','kind':'route'}
    rows=[dict(day=n,module_id=f'd{n}',overnight={'value':label}) for n,label in
          enumerate(['A','B','A',None],1)]
    attach_itinerary_anchors(product,{'days':rows,'overnight_sequence':{'status':'success',
                              'different_label_from_previous_night_on_days':[2,3]}})
    wire,_=turn_brief.compose_brief('advisor',None,[],{'current_product_evidence':{'products':[product]}},{})
    focus=json.loads(wire.splitlines()[-1])
    ref=focus['reference_stays']['by_route']['r']
    assert ref['documented_night_count']==3
    assert ref['different_label_from_previous_night_on_days']==[2,3]
    assert [n[2] for n in product['overnight_sequence']['night_labels']]==['A','B','A']


def test_contact_is_a_deliberate_current_turn_choice_without_expanding_permission(env):
    sessions,_=env
    snap=snapshot()
    cfg=snap['config']
    with sessions() as db:
        db.get(Record,'r').payload=snap
        db.commit()

    def fields(tools):
        return {t['function']['name']:t['function']['parameters']['properties']
                for t in tools if t['function']['name'] in ('present','consult_guest')}

    def choices(ctx):
        contracted=visible_contracts(release_tool_contracts(snap),cfg,'sales',ctx)
        return fields(turn_brief.tool_menu(contracted,cfg,ctx))

    read=dict(tool='load_skill',requested_now=True,arguments={'name':'contact'},result={'status':'success'})
    def context(source):
        return {'retrieved_evidence':{'sources':[source],'release_digest':snap['digest']}}

    for src in (dict(read,requested_now=False),dict(read,result={'status':'not_applicable'}),
                dict(read,arguments={'name':'planning'})):
        assert all('invitation' not in spec for spec in choices(context(src)).values())
    invited={**context(read),'recorded_contact_invitations':[{'message_id':'previous'}]}
    assert all('invitation' not in spec for spec in choices(invited).values())

    calls=[]
    class Advisor:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*args,**kwargs):
            calls.append(fields(tools))
            if len(calls)==1:
                yield dict(type='tool',name='consult_guest',id='premature',
                           arguments=json.dumps(dict(invitation='line',display_language='en',
                                                     customer_message='Not approved.')))
                yield dict(type='tool',name='load_skill',id='intent',arguments='{"name":"contact"}')
            else:
                yield dict(type='tool',name='consult_guest',id='propose',
                           arguments=json.dumps(dict(invitation='line',display_language='en',
                                                     customer_message='I can send the itinerary.')))
    asyncio.run(reception(sessions,'j',Advisor))
    assert len(calls)==2
    assert set(calls[0])==set(calls[1])=={'present','consult_guest'}
    assert all('invitation' not in spec for spec in calls[0].values())
    assert all(spec['invitation']['enum']==['line'] for spec in calls[1].values())
    with sessions() as db:
        assert any(t.payload['result'].get('reason')=='invitation_not_offered' for t in records(db,'tool'))
        assert len(records(db,'contact_invitation'))==1
        assert [m.payload['content'] for m in messages(db)]==['I can send the itinerary.\nEnglish LINE?']
