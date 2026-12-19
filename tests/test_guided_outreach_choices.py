"""Scheduled service choices must match their actual execution boundary."""
from copy import deepcopy

import pytest

from beta.advisor_service import outreach_menu, outreach_allowed
from beta.catalog_release import compile_catalog_release
from beta.db import Job, Record
from beta.turn_brief import decode_action
from test_advisor_delivery import agent, line, messages
from test_advisor_execution_receipts import env
from test_service_decisions import candidate, menu


@pytest.fixture
def scoped(env):
    base=candidate()
    config=base['config']
    opts=config['delivery_choices']
    opts['answers']['terms']['dimensions']=['meals']
    opts['short_replies']['walk']=dict(topic='interests',text=line('Fewer stairs or shorter walks?'))
    snap=compile_catalog_release(config,base['catalog'],trial=True)
    with env[0]() as db:
        db.get(Record,'r').payload=snap
        job=db.get(Job,'j')
        job.kind='followup'
        job.payload={**job.payload,'purpose':'value_followup','opportunity':{'product_id':'route'}}
        db.commit()
    return env[0],snap


def schema(snap,pid='route',mode='sales'):
    return outreach_menu(menu(snap,{}),snap['config'],product_id=pid,mode=mode)


def props(tools,name):
    return next(t['function']['parameters']['properties'] for t in tools if t['function']['name']==name)


def test_offered_fact_can_be_committed_for_right_route_only(scoped):
    sessions,snap=scoped
    fields=props(schema(snap),'present')['reply_fields']
    assert set(fields['items']['enum'])=={'stay_pattern','answer.terms'}
    assert 'Terms for this route' in fields['description']
    with sessions() as db:
        e=agent(db,snap)
        args=dict(kind='reply',ids=['route'],reply_fields=['answer.terms'],display_language='en')
        for n,change in enumerate((dict(ids=['r']),dict(reply_fields=['answer.document']),
                                   dict(related_advice='Unsupported'),dict(invitation='line'),
                                   dict(reply_fields=['stay_pattern','answer.terms']))):
            assert e.execute('present',dict(args,**change),f'bad{n}')['status']!='success'
        assert not messages(db)
        result=e.execute('present',args,'yes')
        assert result['status']=='success',result
        msg,=messages(db)
        assert msg.payload['source_receipt']['fields']['answer.terms']['fact_ids']==['route-guide']
        assert msg.payload['scheduled_service']


def test_unbound_and_wrong_scope_hide_product_actions(scoped):
    sessions,snap=scoped
    unbound=schema(snap,None)
    assert not {'show_detail','present'} & {f['function']['name'] for f in unbound}
    assert props(unbound,'quick_reply')
    assert 'answer.terms' not in props(schema(snap,mode='platform'),'present')['reply_fields']['items']['enum']
    with sessions() as db:
        job=db.get(Job,'j')
        job.payload={**job.payload,'opportunity':{}}
        e=agent(db,snap)
        for n,kwargs in enumerate((dict(kind='recommendation',detail_key='stay'),
                                   dict(kind='reply',reply_fields=['stay_pattern']))):
            args=dict(ids=['route'],display_language='en',**kwargs)
            assert e.execute('present',args,f'bad{n}')['reason']=='choose_available_service_or_wait'
        assert not messages(db)


@pytest.mark.parametrize('override',[dict(dimensions=['age']), dict(dimensions=['meals','booking']),
                                       dict(fields_only=True),dict(ask_for='composition'),
                                       dict(clarify_with='new'),dict(promise_here=True)])
def test_declared_risky_or_conditional_field_not_opened(scoped,override):
    _,snap=scoped
    config=deepcopy(snap['config'])
    config['delivery_choices']['answers']['terms'].update(override)
    args=dict(kind='reply',ids=['route'],reply_fields=['answer.terms'],display_language='en')
    assert not outreach_allowed(config,args,product_id='route',mode='sales')


def test_clarifying_question_is_visible_and_deduplicated_across_languages(scoped):
    sessions,snap=scoped
    wire=schema(snap)
    assert 'shorter walks' in props(wire,'quick_reply')['choice']['description']
    with sessions() as db:
        e=agent(db,snap)
        for loc in ('zh_hant','en'):
            name,args,error=decode_action('quick_reply',dict(choice='walk',locale=loc),wire,snap['config'])
            assert not error
            result=e.execute(name,args,loc)
            if loc=='en':
                assert result['reason']=='same_question_since_guest'
        msg,=messages(db)
        assert msg.payload['asked_for']==['interests']
