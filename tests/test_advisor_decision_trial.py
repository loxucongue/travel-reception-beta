"""Offline request checks. A visible option is not a live model's decision."""
import asyncio
from copy import deepcopy
import json

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from beta.advisor_service import prepare_contact_method, short_menu, scheduled_menu, outreach_menu
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.db import Base, Job, put
from beta.domain import TripNeeds
from beta.turn_brief import decode_action
from scripts.sales_decision_trial import ADVISOR_SOURCE, TRIAL, build_advisor_trial, read


def setup_choice():
    text=read(ADVISOR_SOURCE)['share_for_discussion']
    contact={'at_contact_decision':True,'service_modes':['sales'],'status':'candidate'}
    cfg={'scoped_methods':{'desk':contact},'tools':['load_skill','present'],'skills':{'contact':{}},
         'modes':{'sales':{'proactive_contact':True},'here':{'proactive_contact':False}},
         'delivery_choices':{'guided_delivery':True,'self_service':True,'single_delivery':True,
            'advisor_decision':True,'reviewed_service_actions':True,'practice':[{}],
            'channels':{'line':{'name':'LINE','modes':['sales']}},
            'short_replies':{'share':dict(topic='',text=text),
                             'quoted':dict(topic='',text=text,after_quote=True)}}}
    focus=dict(progress=dict(trigger='guest_message',inbound_event='u',
                             advisor_side={'last_reply_id':'a'}))
    return cfg, {'conversation_focus':focus,'active_release_id':'r'}


def test_method_available_on_the_next_exchange_only_with_scope_and_permission(monkeypatch):
    cfg,ctx=setup_choice()
    called=[]
    def load(snapshot,name,args,mode):
        called.append((name,args['name'],mode))
        return {'status':'success','instructions':'Editorial advice'}
    monkeypatch.setattr('beta.catalog_actions.read_call',load)
    prepare=lambda view,mode='sales',**kwargs: prepare_contact_method({'config':cfg},mode,view,**kwargs)
    assert prepare(ctx)
    assert not prepare(ctx,quote_timer=True)
    assert not prepare(ctx,'here')
    for patch in [
        {'recorded_contact_invitations':[{'id':'i'}]},
        {'invitation_history':{'has_older':True}},
        {'human_control':{'owner':'advisor'}},
        {'advisor_collaboration':{'active':True}},
        {'_invitation_permission':{'blocked':'declined'}},
        {'_invitation_permission':{'blocked':'quote_contact_delay'}},
        {'conversation_focus':{'progress':{'trigger':'guest_message','inbound_event':'u'}}},
        {'conversation_focus':{'progress':{'trigger':'scheduled_review'}}},
        {'conversation_focus':dict(ctx['conversation_focus'],open_condition={'id':'q'})},
    ]:
        assert not prepare({**ctx,**patch})
    cfg['scoped_methods']['desk']['status']='retired'
    assert not prepare(ctx)
    cfg['scoped_methods']['desk']['status']='candidate'
    cfg['delivery_choices'].pop('advisor_decision')
    assert not prepare(ctx)
    assert called==[('load_skill','contact','sales')]


@pytest.mark.parametrize('locale',['zh_hant','zh_hans','en'])
def test_service_here_is_not_a_contact_request_or_a_scheduled_promotion(locale):
    cfg,_=setup_choice()
    tool=short_menu(cfg,{},previous={'locale':locale})
    props=tool['function']['parameters']['properties']
    assert props['choice']['enum']==['share'] and 'invitation' not in props
    args=dict(choice='share',locale=locale)
    _,action,error=decode_action('quick_reply',args,[tool],cfg)
    assert not error and action['customer_message']==read(ADVISOR_SOURCE)['share_for_discussion'][locale]
    assert 'invitation' not in action and 'asked_for' not in action
    assert decode_action('quick_reply',{**args,'invitation':'line'},[tool],cfg)[2]
    assert not scheduled_menu([tool],cfg) and not outreach_menu([tool],cfg)
    with_choice=short_menu(cfg,{'invitation':{'type':'string','enum':['line']}})
    _,action,error=decode_action('quick_reply',{**args,'invitation':'line'},[with_choice],cfg)
    assert not error and action['reviewed_offer']=='share' and action['invitation']=='line'
    cfg['delivery_choices'].pop('advisor_decision')
    assert not short_menu(cfg,{})['function']['parameters']['properties']['choice']['enum']


def capture(tmp_path,trial,node,*,registered=False):
    """Run the real loop up to the injected local sink. No generation or provider access."""
    engine=create_engine('sqlite:///'+str(tmp_path/'wire.db'))
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    seen={}
    class Captured(Exception):
        pass
    class Sink:
        def __init__(self,_): pass
        async def stream(self,system,messages,tools,*args,**kwargs):
            seen.update(system=system,history=messages,tools=tools)
            raise Captured
            yield  # async generator
    try:
        with sessions() as db:
            put(db,'release',trial,id='r')
            put(db,'trip',TripNeeds(customer_id='c').model_dump(mode='json'),id='t')
            session=put(db,'session',{'release_id':'r','trip_id':'t','mode':node['mode'],
                                      'market':node['market'],'entry_id':node['entry']},id='s')
            for row in node['prior']:
                message=put(db,'message',{k:row[k] for k in ('role','content','occurred_at')},owner='s')
                if registered and row['source_event']==28763:
                    # A separate reviewed-receipt counterfactual. Do not turn
                    # unindexed text into contact metadata in the raw case.
                    put(db,'contact_invitation',{'message_id':message.id,'source_revision':1},owner='s')
            for part in node['parts']:
                current=put(db,'message',{'role':'user','content':part['input'],
                                          'occurred_at':part['timestamp']},owner='s')
            db.add(Job(id='j',owner='s',kind='reception',status='running',dedup_key='j',
                       payload={'revision':session.revision,'message_id':current.id}))
            db.commit()
        with frozen_business_time(node['clock']), pytest.raises(Captured):
            asyncio.run(reception(sessions,'j',Sink))
    finally:
        engine.dispose()
    system=seen['system']
    focus=json.loads(system.split('Current conversation focus (original speech, not policy):\n')[1].splitlines()[0])
    menu={t['function']['name']:t['function']['parameters']['properties'] for t in seen['tools']}
    return focus['turn_task'],menu,seen['history']


ARCHIVE=TRIAL/'flash'/'p0-19'/'three'


@pytest.fixture(scope='module')
def candidate():
    if not (ARCHIVE/'870T5.json').is_file():
        pytest.skip('Protected historical fixture not available')
    return build_advisor_trial()


@pytest.mark.parametrize('turn,variant',[(3,'raw'),(5,'raw'),(5,'registered'),(5,'no_prior')])
def test_frozen_history_at_actual_request_boundary(tmp_path,candidate,turn,variant):
    node=deepcopy(read(ARCHIVE/f'870T{turn}.json'))
    if variant=='no_prior':
        node['prior']=[p for p in node['prior'] if p['source_event']!=28763]
    task,menu,history=capture(tmp_path,candidate,node,registered=variant=='registered')
    assert history[-1]['content'].endswith(node['message'])
    assert history[-2]['content']==node['prior'][-1]['content']
    assert task['advisor_method'].startswith(read(ADVISOR_SOURCE)['rules'][0])
    assert task['advisor_method'].count('Record actual channel choice')==1
    assert 'share_for_discussion' in menu['quick_reply']['choice']['enum']
    if variant=='registered':
        assert task['contact']['invitation_on_record']
        assert all('invitation' not in props for props in menu.values())
    else:
        assert task['previous_words_as_history_only']['last_words']==node['prior'][-1]['content'][-172:]
        assert 'load_skill' not in task['contact']['available_if_useful']
        assert 'invitation' in menu['consult_guest'] and 'invitation' in menu['quick_reply']
        if turn==5:
            prior=next(p for p in read(ARCHIVE/'870T5.json')['prior'] if p['source_event']==28763)
            assert (prior['content'] in [p['last_words'] for p in
                    task['earlier_endings_as_history_only']])==(variant=='raw')
