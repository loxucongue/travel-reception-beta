import asyncio
import json
import pytest
from sqlalchemy import select
from beta.db import Job,Record,public
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.execution_guard import current,Superseded
from test_boundaries import env
from test_human_control import case,operator,START
from test_catalog_execution import context,execute


def supplement(env):
    c,sid=case(env)
    with frozen_business_time(START):r=operator(c,sid,'advisor_supplement',content='I have explained the room arrangement; please continue with any remaining trip questions.')
    assert r.status_code==200,r.text
    return c,sid,r.json()['job_id']


def test_supplement_retires_old_turn_and_is_idempotent_without_human_takeover(env):
    c,sid,jid=supplement(env)
    with env[1]() as db:
        event=db.scalar(select(Record).where(Record.kind=='operator_event',Record.owner==sid))
        body={k:v for k,v in event.payload['request'].items() if k!='actor_id'}
        old=list(db.scalars(select(Job).where(Job.owner==sid,Job.id!=jid)))
        assert old and all(j.status=='cancelled' for j in old)
        assert not db.get(Record,sid).payload.get('handoff')
    assert c.post(f'/api/sessions/{sid}/operator',json=body).json()['job_id']==jid
    with env[1]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))==2
        assert len(list(db.scalars(select(Job).where(Job.owner==sid,Job.status=='queued'))))==1


def test_supplement_cannot_clear_human_ownership(env):
    c,sid=case(env)
    operator(c,sid,'takeover')
    r=operator(c,sid,'advisor_supplement','not_a_resume','Just adding a detail')
    assert r.status_code==409 and 'explicitly resume' in r.text
    with env[1]() as db:assert db.get(Record,sid).payload['handoff']


@pytest.mark.parametrize('answer',[True,False])
def test_same_agent_can_continue_or_wait_without_recounting_as_proactive(env,answer):
    c,sid,jid=supplement(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,tools,*args):
            event=json.loads(messages[-1]['content'])
            assert event['origin']=='authenticated_operator' and not event['customer_message']
            assert 'advisor_collaboration' in system
            assert messages[-2]['role']=='assistant' and '[Advisor reply]' not in messages[-2]['content']
            assert 'prior_replies_by_message_position' in system and 'advisor' in system
            assert 'update_trip' in {t['function']['name'] for t in tools}
            if answer:yield {'type':'text','text':'The remaining point is the itinerary; here is how we can discuss it.'}
            else:yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"Advisor already covered the current question"}'}
    with frozen_business_time(START):asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        s=db.get(Record,sid);j=db.get(Job,jid)
        assert j.status=='completed' and not s.payload.get('handoff')
        assert not s.payload.get('last_followup_at')
        assert len(list(db.scalars(select(Record).where(Record.kind=='message',Record.owner==sid))))==(3 if answer else 2)


def test_new_customer_during_supplement_discards_old_generation(env):
    c,sid,jid=supplement(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            r=c.post(f'/api/sessions/{sid}/messages',json={'content':'Actually please change the question','request_id':'new_customer_msg'})
            assert r.status_code==200
            yield {'type':'text','text':'Discarded old response'}
    with frozen_business_time(START),pytest.raises(Superseded):asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        assert db.get(Job,jid).status=='cancelled'
        assert not any(e.payload.get('content')=='Discarded old response' for e in db.scalars(select(Record).where(Record.owner==sid)))


def test_supplement_requires_a_real_advisor_source(env):
    _,sid,jid=supplement(env)
    with env[1]() as db:
        j=db.get(Job,jid);j.status='running';j.payload={**j.payload,'advisor_message_id':j.payload['message_id']}
        db.commit()
        with pytest.raises(Superseded,match='source_missing'):current(db,jid)


def test_supplement_preserves_partial_introduction_and_does_not_repeat(context):
    from test_introduction import catalog
    from beta.catalog import Catalog
    from beta.human_control import operate
    context[1]['catalog']=Catalog.model_validate(catalog()).model_dump(mode='json')
    args={'kind':'introduction','ids':['r'],'introduction_limit':1}
    assert execute(context,'present',args,'part-one')['next_item_index']==1
    with context[0]() as db:
        s=db.get(Record,'session')
        result=operate(db,s,'test-operator',{'action':'advisor_supplement','content':'The first highlight is explained.',
            'revision':s.revision,'request_id':'intro_supplement'})
        db.commit()
        assert result['job_id'] and not s.payload.get('handoff')
    remaining=execute(context,'present',args,'part-two')
    assert remaining['start_item_index']==1 and remaining['complete']
    assert execute(context,'present',args,'no-repeat')['already_presented']


def test_advisor_supplement_during_original_generation_discards_old_answer(env):
    c,sid=case(env)
    with env[1]() as db:
        old=db.scalar(select(Job).where(Job.owner==sid,Job.kind=='reception'))
        old.status='running';old_id=old.id;db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,*args):
            assert operator(c,sid,'advisor_supplement',content='I have covered part of this.').status_code==200
            yield {'type':'text','text':'Old content based on obsolete context'}
    with frozen_business_time(START),pytest.raises(Superseded):asyncio.run(reception(env[1],old_id,Model))
    with env[1]() as db:
        assert db.get(Job,old_id).status=='cancelled'
        assert db.scalar(select(Job).where(Job.owner==sid,Job.status=='queued')).payload['trigger']=='advisor_supplement'
        assert not any(e.payload.get('content')=='Old content based on obsolete context' for e in db.scalars(select(Record).where(Record.owner==sid)))


def test_supplement_annotation_replays_operator_event_instead_of_customer(env,monkeypatch):
    from beta.annotation_replay import annotated_case
    from beta.evaluation import evaluate
    from test_evaluation_lifecycle_background import start,verdict
    _,sid,jid=supplement(env)
    with env[1]() as db:db.get(Job,jid).status='running';db.commit()
    class Model:
        def __init__(self,_):pass
        async def stream(self,system,messages,*args):
            if system.startswith('评估接待演练'):yield verdict();return
            assert json.loads(messages[-1]['content'])['event']=='advisor_supplement'
            yield {'type':'text','text':'I can continue with the remaining itinerary information.'}
    with frozen_business_time(START):asyncio.run(reception(env[1],jid,Model))
    with env[1]() as db:
        s=db.get(Record,sid);j=db.get(Job,jid)
        data={'message_id':j.result['message_id'],'reason':'Continue without repeating','expected':'Use advisor context',
            'snapshot':{'session':public(s),'release':public(db.get(Record,s.payload['release_id'])),
                'events':[public(e) for e in db.scalars(select(Record).where(Record.owner==sid).order_by(Record.created_at,Record.id))]}}
    scenario=annotated_case(data)
    assert scenario['turns']==[]
    assert scenario['fixture']['events'][0]['kind']=='advisor_supplement'
    eid=start(env,monkeypatch,scenario)
    asyncio.run(evaluate(env[1],eid,Model))
    with env[1]() as db:
        result=db.scalar(select(Record).where(Record.kind=='evaluation_case',Record.owner==eid)).payload
        assert not result['failure'],result
        assert not db.get(Record,result['session_id']).payload.get('handoff')
