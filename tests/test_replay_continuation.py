import asyncio
from datetime import datetime,timedelta
from hashlib import sha256
import json

import pytest
from httpx import ConnectError, RemoteProtocolError

from beta.db import Job, Record, put
from beta.providers import ModelUnavailable
from scripts.timed_rehearsal import replay
from scripts.timed_audit import check_prefix, same_reception
from test_timed_rehearsal import env, sample, candidate


def test_only_consume_later_input_and_preserve_failure(tmp_path,env):
    sessions=env[0]
    case,parts=sample()
    for item in parts[1:]:
        item['timestamp']=(datetime.fromisoformat(item['timestamp'])+timedelta(seconds=100)).isoformat()
    case['turn_times'][1]=parts[-1]['timestamp']
    snap=candidate()
    with sessions.begin() as db:
        db.get(Record,'r').payload=snap
        put(db,'budget',dict(approved=False,limit_cny=0,reserved_cny=0),id='model-budget')
    manifest=dict(cases=[case],release_id='r',digest=snap['digest'],model_spec=snap.get('model_spec'))
    calls=[]
    class Fake:
        def __init__(self,profile,observe,stop):
            self.observe=observe
        async def stream(self,system,history,tools,*args,**kwargs):
            calls.append(history)
            self.observe({'messages':history})
            if len(calls)==1:
                raise ModelUnavailable('Invalid tool envelope in message stream')
            yield dict(type='text',text='I see.')
    def run(resume):
        return asyncio.run(replay(sessions,tmp_path,manifest,case,parts,make_provider=Fake,continue_failed=resume))
    with pytest.raises(ValueError,match='Unfinished job'):
        run(False)
    archive=tmp_path/'100-B-1.json'
    before=archive.read_bytes()
    request=tmp_path/'requests/100-B-1/001.json'
    request_before=request.read_bytes()
    data=run(True)
    assert request.read_bytes()==request_before
    assert data['continuations'][0]['sha256']==sha256(before).hexdigest()
    assert data['customer_tape_complete'] and data['failed_jobs']
    assert data['dialogue'][0]==json.loads(before)['dialogue'][0]
    assert len(data['arrival_log'])==3 and len(data['dialogue'])==2
    with sessions() as db:
        assert db.get(Job,data['parent_id']).status=='failed'
    with pytest.raises(ValueError,match='closed failure'):
        run(True)


def test_reject_future_wrong_or_missing_messages():
    events=[('a',dict(revision=2,content='Hello')),('b',dict(revision=3,content='New'))]
    first,second=[dict(role='user',content='[event_id='+key+'] '+data['content']) for key,data in events]
    assert check_prefix([first],2,events)==1
    assert check_prefix([first,second],3,events)==2
    for inputs,rev in [([second],2),([first],3),([first,first],2),([],2)]:
        with pytest.raises(ValueError):
            check_prefix(inputs,rev,events)


def test_reconnected_payload_permits_only_scheduling_completion():
    initial = {'message_id':'m','revision':4}
    done = {**initial,'silence_evaluation_checked':True}
    assert same_reception(initial, done) and same_reception(initial, initial)
    for alteration in ({'revision':5}, {'message_id':'n'}, {'silence_evaluation_checked':False}, {'task':'new'}):
        assert not same_reception(initial, {**done,**alteration})


def test_reconnect_offline_once_and_retain_original_attempt(tmp_path,env):
    sessions=env[0]
    case,parts=sample()
    for item in parts[1:]:
        item['timestamp']=(datetime.fromisoformat(item['timestamp'])+timedelta(seconds=100)).isoformat()
    case['turn_times'][1]=parts[-1]['timestamp']
    snap=candidate()
    with sessions.begin() as db:
        db.get(Record,'r').payload=snap
        put(db,'budget',dict(approved=False,limit_cny=0,reserved_cny=0),id='model-budget')
    manifest=dict(cases=[case],release_id='r',digest=snap['digest'],model_spec=snap.get('model_spec'))
    calls=[]
    class Fake:
        def __init__(self,profile,observe,stop):
            self.observe=observe
        async def stream(self,system,history,tools,*args,**kwargs):
            calls.append(history)
            self.observe({'messages':history})
            if len(calls)==1:
                raise ConnectError('network')
            yield dict(type='text',text='I see.')
    def run(resume):
        return asyncio.run(replay(sessions,tmp_path,manifest,case,parts,make_provider=Fake,continue_failed=resume,recover_connection=resume))
    with pytest.raises(ValueError,match='Unfinished job'):
        run(False)
    archive=tmp_path/'100-B-1.json'
    before=archive.read_bytes()
    request=tmp_path/'requests/100-B-1/001.json'
    request_before=request.read_bytes()
    data=run(True)
    assert request.read_bytes()==request_before
    assert data['continuations'][0]['sha256']==sha256(before).hexdigest()
    assert data['customer_tape_complete'] and data['failed_jobs']
    old=json.loads(before)['dialogue'][0]['job_id']
    assert data['arrival_log'][0]['failed_job_id']==old
    assert (tmp_path/'100-B-1.paused-1').read_bytes()==before
    assert data['dialogue'][0]['job_id']!=old
    assert data['dialogue'][0]['job_status']=='completed'
    assert data['dialogue'][0]['output']=='I see.'
    with sessions() as db:
        assert db.get(Job,old).status=='failed'
        assert db.get(Job,old).payload==db.get(Job,data['dialogue'][0]['job_id']).payload
    assert len(data['arrival_log'])==3 and len(data['dialogue'])==2
    with sessions() as db:
        assert db.get(Job,data['parent_id']).status=='failed'
    with pytest.raises(ValueError,match='closed failure'):
        run(True)


def test_reconnect_last_bubble_preserves_interrupted_jobs(tmp_path,env):
    sessions=env[0]
    case,parts=sample()
    snap=candidate()
    with sessions.begin() as db:
        db.get(Record,'r').payload=snap
        put(db,'budget',dict(approved=False,limit_cny=0,reserved_cny=0),id='model-budget')
    manifest=dict(cases=[case],release_id='r',digest=snap['digest'],model_spec=snap.get('model_spec'))
    stopped=[]
    class Fake:
        def __init__(self,profile,observe,stop):
            self.observe=observe
            self.stop=stop
        async def stream(self,system,history,tools,*args,**kwargs):
            self.observe({'messages':history})
            if not stopped:
                from beta.execution_guard import Superseded
                stopped.append(True)
                assert await asyncio.to_thread(self.stop.wait,2)
                await asyncio.sleep(.08)
                raise Superseded()
            if len(stopped)==1:
                stopped.append(True)
                raise RemoteProtocolError('Server disconnected without sending a response.')
            yield dict(type='text',text='I see.')
    for p in parts[1:]:
        p['timestamp']=(datetime.fromisoformat(p['timestamp'])+timedelta(seconds=.6)).isoformat()
    case['turn_times'][-1]=parts[-1]['timestamp']
    def run(resume):
        return asyncio.run(replay(sessions,tmp_path,manifest,case,parts,make_provider=Fake,
                                  continue_failed=resume,recover_connection=resume))
    with pytest.raises(ValueError,match='Unfinished job'):
        run(False)
    archive=tmp_path/'100-B-1.json'
    before=archive.read_bytes()
    saved=json.loads(before)
    bad=json.loads(before)
    bad['dialogue'][-1]['interrupted'][0]['output']='help'
    archive.write_text(json.dumps(bad),'utf8')
    with pytest.raises(ValueError,match='prior bubble'):
        run(True)
    archive.write_bytes(before)
    data=run(True)
    assert data['customer_tape_complete'] and data['failed_jobs']==saved['failed_jobs']
    assert (tmp_path/'100-B-1.paused-3').read_bytes()==before
    assert data['dialogue'][-1]['input']==case['turns'][-1]
    assert data['dialogue'][-1]['interrupted']==saved['dialogue'][-1]['interrupted']
    assert data['dialogue'][-1]['output']=='I see.'
    assert len(data['arrival_log'])==3
    assert data['arrival_log'][-1]['failed_job_id']==saved['dialogue'][-1]['job_id']
    with sessions() as db:
        assert db.get(Job,data['parent_id']).status=='failed'
