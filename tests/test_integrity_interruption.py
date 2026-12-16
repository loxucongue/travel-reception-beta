"""Interleave real Beta API events with the tool loop, never with a paid model."""
import asyncio
import json

import pytest
from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception
from beta.db import Job, Record, put
from beta.execution_guard import Superseded
from test_boundaries import client, env
from test_human_control import operator
from test_introduction import catalog
from test_reference_prices import graph


def create(c, sessions, data, release_id):
    version = compile_catalog_release(default_configuration('catalog'), data, trial=True)
    with sessions.begin() as db:
        put(db, 'release', version, id=release_id)
    r = c.post('/api/sessions', json={'release_id':release_id, 'mode':'platform'})
    assert r.status_code == 200, r.text
    return r.json()['id']


def incoming(c,sid,key,text):
    r = c.post(f'/api/sessions/{sid}/messages',json={'request_id':key, 'content':text})
    assert r.status_code == 200, r.text
    return r.json()['job_id']


def run(sessions,jid,probe):
    with sessions.begin() as db:
        job = db.get(Job,jid)
        assert job.status == 'queued'
        job.status = 'running'
    asyncio.run(reception(sessions,jid,probe))


def call(name,**args):
    return {'type':'tool','name':name,'id':name,'arguments':json.dumps(args)}


def saved(sessions,sid,kind):
    with sessions() as db:
        return [record.payload for record in db.scalars(select(Record).where(
            Record.owner==sid,Record.kind==kind).order_by(Record.created_at,Record.id))]


class Offline:
    def __init__(self, profile):
        self.round=0


@pytest.mark.parametrize('completed_first',[False,True])
def test_three_guest_events_between_tool_selection_and_commit(env,completed_first):
    """Customer additions cancel stale work, preserving what is already visible."""
    sessions=env[1]
    c=client(env)
    sid=create(c,sessions,catalog(),'pinned')
    first=incoming(c,sid,'guest_001','Show this route')
    later=[]
    ids=['r']
    displayed=[]
    class Before(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                yield call('present',kind='introduction',ids=ids,
                           introduction_limit=2 if completed_first else 1)
                return
            assert self.round==2
            # A complete action is proposed. The stream is not yet closed,
            # so the old action must not be committed after the guest arrives.
            yield call('present',kind='consultation',ids=ids,customer_message='stale closing')
            displayed.extend(saved(sessions,sid,'presentation'))
            assert len(displayed)==1 and displayed[0]['complete'] is completed_first
            for n,txt in enumerate(('Two guests','Maybe three','Continue, please'),start=2):
                later.append(incoming(c,sid,f'guest_00{n}',txt))
            assert incoming(c,sid,'guest_004','Continue, please')==later[-1]

    with pytest.raises(Superseded):
        run(sessions,first,Before)
    assert len(later)==3
    with sessions() as db:
        for jid in (first,*later[:-1]):
            job=db.get(Job,jid)
            assert job.status=='cancelled' and job.result['reason']=='customer_superseded'
        assert db.get(Job,later[-1]).status=='queued'
    assert all(r['role']=='user' for r in saved(sessions,sid,'message'))
    assert len(saved(sessions,sid,'tool'))==1

    class Latest(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                assert len(messages)==4
                assert all(m['role']=='user' for m in messages)
                assert [m['content'].split('] ',1)[-1] for m in messages]==[
                    'Show this route','Two guests','Maybe three','Continue, please']
                assert 'stale closing' not in system
                assert 'recorded_introductions' in system
                yield call('present',kind='introduction',ids=ids)
                return
            assert self.round==2
            result=json.loads(messages[-1]['content'])
            assert result['complete']
            assert bool(result.get('already_presented')) is completed_first
            yield {'type':'text','text':'Current answer only'}

    run(sessions,later[-1],Latest)
    visible=saved(sessions,sid,'presentation')
    assert [x['id'] for r in visible for x in r['items']]==['first','second']
    assert len(visible)==(1 if completed_first else 2)
    assert [r['content'] for r in saved(sessions,sid,'message') if r['role']=='assistant']==['Current answer only']


def test_prior_price_selected_during_generation_never_carries_into_changed_party(env):
    sessions=env[1]
    c=client(env)
    sid=create(c,sessions,graph(),'price-source')
    first=incoming(c,sid,'guest_001','Example price for three adults?')
    handover={}

    class Before(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                yield call('quote',product_id='r',party_size=3,children=0,group_type='shared',query_scope='reference')
                return
            assert self.round==2
            price=json.loads(messages[-1]['content'])
            handover['card']=price['current_consultation']['mixed_question_option']['price_card']
            yield call('present',**handover['card'])
            handover['new']=incoming(c,sid,'guest_002','Correction. Two adults and one child.')

    class After(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                assert 'Two adults and one child.' in messages[-1]['content']
                # Even if the agent attempts to reuse the old calculation,
                # the tool must check the session revision before display.
                yield call('present',**handover['card'])
                return
            assert self.round==2
            result=json.loads(messages[-1]['content'])
            assert result['reason']=='quote_context_changed'
            yield {'type':'text','text':'The child rate is not established.'}

    with frozen_business_time('2026-12-06T12:00:00+08:00'):
        with pytest.raises(Superseded):
            run(sessions,first,Before)
        run(sessions,handover['new'],After)
    assert not saved(sessions,sid,'presentation')
    assert [m['content'] for m in saved(sessions,sid,'message') if m['role']=='assistant']==[
        'The child rate is not established.']


@pytest.mark.parametrize('takeover',[False,True])
def test_parallel_new_version_does_not_rebind_existing_session_or_override_human(env,takeover):
    sessions=env[1]
    c=client(env)
    sid=create(c,sessions,catalog(),'release-1')
    first=incoming(c,sid,'guest_001','Please show me the trip.')
    new={}

    class Before(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==2:
                yield {'type':'text','text':'Initial itinerary shown.'}
                return
            yield call('present',kind='introduction',ids=['r'])
            second=catalog()
            second['entities'][0]['facts'][1]['value']='new version detail'
            second['introductions'][0]['version']='2'
            new['sid']=create(c,sessions,second,'release-2')
            new['job']=incoming(c,new['sid'],'guest_001','Show me the revised trip.')
            if takeover:
                assert operator(c,sid,'takeover').status_code==200

    if takeover:
        with pytest.raises(Superseded):
            run(sessions,first,Before)
        assert not saved(sessions,sid,'presentation')
        held=incoming(c,sid,'guest_002','Did anything change?')
        with sessions() as db:
            assert db.get(Record,sid).payload['handoff']
            assert db.get(Job,held).result['held_for_advisor']
            assert db.get(Job,first).status=='cancelled'
    else:
        run(sessions,first,Before)
        original,=saved(sessions,sid,'presentation')
        assert original['release_id']=='release-1' and original['package_version']=='1'
        assert original['items'][0]['value']=='再看亮点'
    with sessions() as db:
        assert db.get(Record,sid).payload['release_id']=='release-1'
        assert db.get(Job,new['job']).status=='queued'

    class After(Offline):
        async def stream(self,system,messages,*args):
            self.round+=1
            if self.round==1:
                assert len(messages)==1 and 'revised' in messages[0]['content']
                yield call('present',kind='introduction',ids=['r'])
                return
            assert self.round==2
            yield {'type':'text','text':'Updated itinerary shown.'}

    run(sessions,new['job'],After)
    item,=saved(sessions,new['sid'],'presentation')
    assert item['release_id']=='release-2' and item['package_version']=='2'
    assert item['items'][0]['value']=='new version detail'
    assert len(saved(sessions,sid,'presentation'))==(0 if takeover else 1)
