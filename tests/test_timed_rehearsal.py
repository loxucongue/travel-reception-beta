import asyncio
from copy import deepcopy
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from beta.advisor_context import conversation_focus
from beta.business_clock import advancing_business_time, business_now, frozen_business_time
from beta.db import Job, Record, put
from beta.execution_guard import Superseded
from beta.providers import Provider
from scripts.timed_rehearsal import MeteredReplay, arrivals, next_background, replay
from test_advisor_execution_receipts import env
from test_service_decisions import candidate


def sample():
    start=datetime(2026, 11, 12, 5, tzinfo=timezone.utc)
    parts=[dict(timestamp=(start+timedelta(seconds=offset)).isoformat(),input=message,index=i,
                source_turn=turn) for i,(offset,turn,message) in enumerate([
        (0,1,'I need help'),(.055,2,'Two of us'),(.063,2,'Not three')],1)]
    case=dict(id='timed',turns=['I need help','Two of us\nNot three'],
              turn_times=[p['timestamp'] for p in parts[::2]], held_out=False,
              privacy_review='reviewed',group='calibration',mode='sales',source_conversation_id=100)
    return case,parts


def test_refuse_extras_gaps_rewrites_and_blind_material():
    c,p=sample()
    assert [e['part_index'] for e in arrivals(c,p)]==[1,1,2]
    for source in (p[:2],p[::-1],p+[p[-1]], [dict(p[0],input='changed'),*p[1:]]):
        with pytest.raises(ValueError): arrivals(c,source)
    with pytest.raises(ValueError): arrivals(dict(c,held_out=True),p)


def test_history_group_keeps_the_question_and_last_visit():
    def msg(id, role, when, **extra):
        return SimpleNamespace(id=id,payload=dict(role=role,content=id,occurred_at=when,**extra))
    h=[msg('x','user','2026-10-02T23:59:00Z'),
       msg('q','assistant','2026-10-03T00:00:00Z',asked_for=['party_size']),
       msg('a','user','2026-10-07T23:59:00Z'),msg('b','user','2026-10-07T23:59:03Z')]
    f=conversation_focus(h)['progress']
    assert f['guest_interval_hours']==120 and f['inbound_group']==['b','a']
    assert f['last_exchange']['asked_before_this_guest_message']=={'party_size':1}
    assert 'guest_interval_hours' not in conversation_focus(h[-2:])['progress']
    assert 'last_exchange' not in conversation_focus(h,timed=True)['progress']


def test_timer_on_boundary_loses_to_guest_and_clock_resets(env):
    now=datetime(2026,11,6,12,tzinfo=timezone.utc)
    with frozen_business_time(now):
        with advancing_business_time(now+timedelta(days=10)):
            assert business_now()>=now+timedelta(days=10)
        assert business_now()==now
    with env[0]() as db:
        t=Job(kind='followup',owner='s',status='evaluation_pending',dedup_key='later',available_at=now)
        db.add(t)
        db.flush()
        assert next_background(db,'s',now,now,now) is None
        assert next_background(db,'s',now,None,now)==(now,t.id)


def test_discard_late_response_but_read_through_bill(monkeypatch):
    stop=asyncio.Event()
    seen=[]
    async def stream(self):
        yield {'type':'model_metadata'}
        stop.set()
        yield {'type':'text','text':'stale'}
        seen.append('billed')
        yield {'type':'tool','name':'obsolete'}
    monkeypatch.setattr(Provider,'stream',stream)
    instance=object.__new__(MeteredReplay)
    instance.interrupted=stop
    async def go():
        with pytest.raises(Superseded):
            async for event in instance.stream(): seen.append(event['type'])
    asyncio.run(go())
    assert seen==['model_metadata','billed']


def test_inflight_and_waiting_jobs_replaced_without_stale_response(tmp_path,env):
    sessions=env[0]
    case,parts=sample()
    snap=candidate()
    with sessions.begin() as db:
        db.get(Record,'r').payload=snap
        put(db,'budget',dict(approved=False,limit_cny=0,reserved_cny=0),id='model-budget')
    manifest=dict(cases=[case],release_id='r',digest=snap['digest'],model_spec=snap.get('model_spec'))
    request_stops=[]
    class Mock:
        def __init__(self,profile,observe,stop):
            self.stop=stop
        async def stream(self,system,history,tools,*args,**kwargs):
            if not request_stops:
                request_stops.append(self.stop)
                # Thread-safe signal between the inbound API and the worker.
                assert await asyncio.to_thread(self.stop.wait,2)
                await asyncio.sleep(.06)
                raise Superseded()
            assert self.stop is not request_stops[0]
            yield dict(type='text',text='Thank you')
    # Keep the first interval long enough to enter an actual provider on a cold test worker.
    for p in parts[1:]:
        p['timestamp']=(datetime.fromisoformat(p['timestamp'])+timedelta(seconds=.5)).isoformat()
    case['turn_times'][-1]=parts[-1]['timestamp']
    data=asyncio.run(replay(sessions,tmp_path,manifest,deepcopy(case),parts,make_provider=Mock))
    first,second=[row for row in data['dialogue'] if 'input' in row]
    assert data['customer_tape_complete'] and first['job_status']=='cancelled'
    assert first['metrics']['reason']=='customer_superseded'
    assert first['output']=='' and second['interrupted'][0]['job_status']=='cancelled'
    assert second['interrupted'][0]['requests']==0
    assert second['output']=='Thank you' and second['job_status']=='completed'
    assert len(data['arrival_log'])==3 and data['tail']['through']
