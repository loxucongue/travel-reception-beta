"""The model makes the scope decision. The executor must know whether a turn can end."""
from copy import deepcopy
import pytest

from beta.answer_scope import fare_view, guest_turn, needs_fare_choice, offer
from beta.advisor_wire import TurnEvidence
from beta.turn_brief import decode_action
from test_single_delivery import menu, trial
from test_advisor_execution_receipts import env


@pytest.fixture(scope='module')
def snap():
    return trial()


def test_active_only_for_configured_guest_turns(snap):
    cfg = deepcopy(snap['config'])
    assert not guest_turn(cfg,scheduled=False,advisor=False)
    cfg['delivery_choices']['advisor_decision'] = True
    assert guest_turn(cfg,scheduled=False,advisor=False)
    for scheduled,advisor in [(True,False),(False,True)]:
        assert not guest_turn(cfg,scheduled=scheduled,advisor=advisor)


def test_evidence_not_guest_language_controls_availability():
    context={'progress':{'inbound_event':'x'}}
    log=TurnEvidence()
    assert not needs_fare_choice(context,log)
    log.project('search_catalog',dict(status='technical_failure'),{})
    assert not needs_fare_choice(context,log)
    log.project('search_catalog',dict(status='success',matches=[]),{})
    assert needs_fare_choice(context,log)
    assert needs_fare_choice({'progress':{'inbound_group':['x','y']}},TurnEvidence())


@pytest.mark.parametrize('kind',['priced','unpriced'])
def test_multi_input_quotes_require_a_conscious_choice(snap,kind):
    tools=menu(snap)
    config=snap['config']
    offer(tools,check_fare=True)
    arg=dict(kind='reply',quote_source_id='x',ids=['r'])
    raw={'quote_kind':kind,'gap_reply' if kind=='unpriced' else 'presentation_arguments':arg,
         'current_consultation':{'fact_id':'safe','mixed_question_option':{'old':True}}}
    focus={'progress':{'inbound_group':['third','second','first']}}
    view=fare_view(raw,tools,focus)
    assert not {'gap_reply','presentation_arguments'} & view.keys()
    assert view['current_consultation']['fact_id']=='safe'
    paths=view['current_consultation']['fare_delivery']
    assert paths['current_guest_events']==['first','second','third']
    for field in [{},{'fare_covers_turn':1},{'fare_covers_turn':False}]:
        _,args,error=decode_action('present',{**arg,**field},tools,config)
        assert args is None and error['reason']=='choose_fare_completion' and not error['displayed']
    for choice in ('fare_then_continue','complete_fare_reply','fare_and_separate_answer'):
        wire=deepcopy(paths[choice])
        name=wire.pop('tool')
        wire.pop('add',None)
        if name=='consult_guest':
            wire.update(customer_message='Your other question needs a timetable.',verification=None)
        _,args,error=decode_action(name,wire,tools,config)
        assert not error and 'fare_covers_turn' not in args
        assert args['quote_source_id']=='x' and args['ids']==['r']
        if name=='present':
            assert args['kind']==('quote' if choice=='fare_then_continue' else 'reply')
    assert not decode_action('present',arg,menu(snap),config)[2]
    assert 'fare_covers_turn' not in arg
    assert decode_action('present',{**arg,'fare_covers_turn':True},menu(snap),config)[2]


def test_section_completion_is_explicit_and_local_to_the_offered_menu(snap):
    raw={'product_id':'r','display_language':'zh','section':'room'}
    tools=menu(snap)
    assert not decode_action('show_detail',raw,tools)[2]
    offer(tools,check_fare=False)
    assert decode_action('show_detail',raw,tools)[2]['reason']=='choose_detail_completion'
    for more in (True,False):
        name,args,error=decode_action('show_detail',{**raw,'more_questions':more},tools)
        assert name=='present' and not error and bool(args.get('more_questions'))==more
    assert not decode_action('show_detail',raw,menu(snap))[2]


@pytest.mark.parametrize('locale',['zh_hant','zh_hans','en'])
def test_acknowledgement_is_only_an_optional_social_action(env,snap,locale):
    from beta.db import put,Record
    from test_advisor_delivery import agent, messages
    local=deepcopy(snap)
    texts=dict(en='Take your time.',zh_hant='好呀～您慢慢看',zh_hans='好的，您慢慢看')
    desk=local['config']['delivery_choices']
    desk.update(advisor_decision=True,closings={'pause':texts})
    tools=menu(local)
    offer(tools,check_fare=False,closings=desk['closings'])
    schema=next(x['function']['parameters'] for x in tools if x['function']['name']=='wait')
    assert schema['$defs']['SocialChoice']['properties']['choice']['enum']==['pause']
    with env[0].begin() as db:
        last=put(db,'message',dict(role='assistant',content='Any questions?'),owner='s')
        turn=put(db,'message',dict(role='user',content='Thanks'),owner='s')
        executor=agent(db,local)
        args=dict(reason='guest pauses',close_after_reply_id=last.id)
        for i,bad in enumerate([dict(language='zh',text='guaranteed'),dict(choice='other',locale=locale)]):
            result=executor.execute('wait',dict(args,acknowledgement=bad),f'try{i}')
            assert result['reason']=='choose_social_closing' and not result['displayed']
        assert executor.execute('wait',args,'silent')['wait']
        assert len(messages(db))==1
        action=dict(args,acknowledgement={'choice':'pause','locale':locale})
        result=executor.execute('wait',action,'ok')
        assert result['status']=='success' and result==executor.execute('wait',action,'ok')
        shown=db.get(Record,result['message_id'])
        assert shown.payload['content']==texts[locale] and shown.payload['in_reply_to']==turn.id
        assert shown.payload['social_choice']=='pause' and len(messages(db))==2
