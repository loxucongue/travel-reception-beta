import asyncio
import json
from datetime import timedelta
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog import Catalog
from beta.domain import TripNeeds
from beta.db import factory,initialize,put,Job,Record,now
from beta.catalog_runtime import reception
from beta.worker import _run_job
from sqlalchemy import select

def setup(tmp_path,mode='sales'):
    e,s=factory('sqlite:///'+str(tmp_path/'f.db'));initialize(e)
    with s() as db:
        cfg=default_configuration('catalog');cfg['policy']['quiet_start']=cfg['policy']['quiet_end']=0
        r=put(db,'release',compile_catalog_release(cfg,Catalog().model_dump(mode='json'),trial=True))
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        c=put(db,'session',{'release_id':r.id,'mode':mode,'trip_id':trip.id,'followup':{'status':'pending'}})
        put(db,'message',{'role':'user','content':'我再考虑一下'},owner=c.id)
        j=Job(kind='followup',dedup_key='f',owner=c.id,status='running',payload={'revision':c.revision,'purpose':'contact_invitation'})
        db.add(j);db.commit();return s,j.id,c.id

def test_followup_can_wait_without_committing_message(tmp_path):
    s,jid,sid=setup(tmp_path)
    class Fake:
        def __init__(self,_):pass
        async def stream(self,system,messages,*_):
            event=json.loads(messages[-1]['content'])
            assert messages[-1]['role']=='user'
            assert event['origin']=='system_scheduler' and event['customer_message'] is False
            assert event['task_id']==jid
            assert event['conversation_language']['guest_event_id']
            assert '我再考虑一下' in messages[-2]['content']
            yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"近期已邀请，无新资料"}'}
    asyncio.run(reception(s,jid,Fake))
    with s() as db:
        assert db.get(Job,jid).result['sent'] is False
        assert db.get(Record,sid).payload['followup']['status']=='waiting'
        assert len(list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message'))))==1


def test_due_event_after_assistant_reply_is_not_customer_memory(tmp_path):
    s,jid,sid=setup(tmp_path)
    with s() as db:
        put(db,'message',{'role':'assistant','content':'您慢慢考虑'},owner=sid)
        db.commit()
    class Fake:
        def __init__(self,_):pass
        async def stream(self,system,messages,*_):
            assert [m['role'] for m in messages]==['user','assistant','user']
            assert messages[-2]['content']=='您慢慢考虑'
            assert '[event_id=' not in messages[-1]['content']
            assert json.loads(messages[-1]['content'])['customer_message'] is False
            # Even if the model mistakes the timer for consent, the ordinary
            # source boundary must reject it, without semantic keyword rules.
            yield {'type':'tool','id':'bad','name':'update_trip','arguments':json.dumps({
                'field':'party_size','value':2,'state':'known',
                'source_id':jid,'quote':'contact_invitation'})}
            yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"Nothing new to add"}'}
    asyncio.run(reception(s,jid,Fake))
    with s() as db:
        messages=list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message')))
        assert len(messages)==2
        assert all('system_scheduler' not in m.payload['content'] for m in messages)
        session=db.get(Record,sid)
        assert db.get(Record,session.payload['trip_id']).payload['party_size']['state']=='unknown'
        trace=db.get(Record,f'{jid}:0:0').payload
        assert trace['result']['status']=='invalid_arguments'
        assert trace['result']['code']=='invalid_customer_source'
        assert trace['result']['state_changed'] is False
        assert 'customer message' in trace['result']['reason']

def test_english_mode_rechecks_policy_at_execution(tmp_path):
    s,jid,_=setup(tmp_path,'platform')
    asyncio.run(_run_job(s,jid))
    with s() as db:assert db.get(Job,jid).status=='cancelled'

def test_new_customer_revision_cancels_due_task(tmp_path):
    s,jid,sid=setup(tmp_path)
    with s() as db:
        db.get(Record,sid).revision+=1;db.commit()
    asyncio.run(_run_job(s,jid))
    with s() as db:assert db.get(Job,jid).status=='cancelled'


def test_followup_response_links_its_exact_decision_boundary(tmp_path):
    from beta.db import public
    from beta.business_clock import frozen_business_time
    from beta.annotation_replay import annotated_case
    s,jid,sid=setup(tmp_path)
    with s() as db:
        put(db,'message',{'role':'assistant','content':'Take your time.'},owner=sid)
        db.commit()
    class Fake:
        def __init__(self,_):pass
        async def stream(self,*_):
            yield {'type':'text','text':'Here is a new reference.'}
    with frozen_business_time('2026-11-29T15:07:00+08:00'):
        asyncio.run(reception(s,jid,Fake))
    with s() as db:
        session=db.get(Record,sid);job=db.get(Job,jid)
        answer=db.get(Record,job.result['message_id'])
        marker=db.get(Record,answer.payload['decision_start_id'])
        assert marker.kind=='decision_start' and marker.owner==sid
        data={'message_id':answer.id,'reason':'review','expected':'use useful new evidence',
            'snapshot':{'session':public(session),
                'release':public(db.get(Record,session.payload['release_id'])),
                'events':[public(r) for r in db.scalars(select(Record).where(Record.owner==sid).order_by(Record.created_at,Record.id))]}}
        case=annotated_case(data)
        assert case['turns']==[]
        assert case['fixture']['events'][0]['business_time']=='2026-11-29T15:07:00+08:00'
        assert len(case['fixture']['history'])==2


def test_followup_language_is_a_conversational_hint_never_a_market_or_map():
    from types import SimpleNamespace
    from beta.catalog_runtime import followup_language
    def row(role, event, **payload):
        return SimpleNamespace(id=event,payload=dict(role=role,**payload))
    history=[row('user','request'),row('assistant','status',action='work_status',rendered_language='en')]
    hint=followup_language(history)
    assert hint['guest_event_id']=='request' and hint['previous_rendered_reply']=='en'
    history.append(row('user','change'))
    assert 'previous_rendered_reply' not in followup_language(history)
    history.append(row('assistant','map',display_language='en'))
    assert 'previous_rendered_reply' not in followup_language(history)
    history.append(row('assistant','quote',source_receipt={'display_language':'zh'}))
    assert followup_language(history)['previous_rendered_reply']=='zh'
    assert followup_language(history)['guest_event_id']=='change'
    assert followup_language([])['guest_event_id'] is None
