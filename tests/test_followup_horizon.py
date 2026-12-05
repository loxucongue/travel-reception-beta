import asyncio
from datetime import datetime, timedelta
import pytest
from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.catalog_runtime import reception
from beta.db import Job, Record, put
from beta.followups import followup_window, prepare_followup
from beta.execution_guard import current, Superseded
from test_followup import setup

START='2026-11-28T12:00:00+08:00'
END='2026-12-05T12:00:00+08:00'


def seeded(tmp_path):
    sessions,jid,sid=setup(tmp_path)
    with sessions() as db:
        message=db.scalar(select(Record).where(Record.owner==sid,Record.kind=='message'))
        message.payload={**message.payload,'occurred_at':START}
        db.commit()
    return sessions,jid,sid


@pytest.mark.parametrize('when,allowed', [('2026-12-05T11:59:59+08:00',True),(END,False),('2026-12-06T12:00:00+08:00',False)])
def test_due_boundary_is_based_on_customer_time(tmp_path,when,allowed):
    sessions,jid,sid=seeded(tmp_path)
    with frozen_business_time(when):assert prepare_followup(sessions,jid) is allowed
    with sessions() as db:
        if not allowed:
            result=db.get(Job,jid).result
            assert result['reason']=='followup_horizon_expired' and result['sent'] is False
            assert result['window']['expires_at']==END
            assert db.get(Record,sid).payload['followup']['status']=='cancelled'


def test_assistant_reply_does_not_extend_horizon_but_new_customer_message_does(tmp_path):
    sessions,jid,sid=seeded(tmp_path)
    with sessions() as db:
        session=db.get(Record,sid)
        put(db,'message',{'role':'assistant','content':'An additional suggestion','occurred_at':'2026-12-04T12:00:00+08:00'},owner=sid)
        db.flush()
        at=datetime.fromisoformat(END)
        assert not followup_window(db,session,{},at)['allowed']
        msg=put(db,'message',{'role':'user','content':'I have another question','occurred_at':'2026-12-04T12:00:00+08:00'},owner=sid)
        db.flush()
        window=followup_window(db,session,{},at)
        assert window['allowed'] and window['source_event_id']==msg.id
        assert window['expires_at']=='2026-12-11T12:00:00+08:00'


def test_scheduling_after_deadline_does_not_create_a_job(tmp_path):
    sessions,jid,sid=seeded(tmp_path)
    with frozen_business_time('2026-12-04T12:00:00+08:00'),sessions() as db:
        session=db.get(Record,sid);session.payload={**session.payload,'followup':None}
        snapshot=db.get(Record,session.payload['release_id']).payload
        before=len(list(db.scalars(select(Job))))
        result=CatalogExecutor(db,session,snapshot,session.revision).execute('schedule_followup',
            {'purpose':'value_followup','due_at':END},'expired-schedule')
        assert result['status']=='not_applicable' and result['reason']=='followup_horizon_expired'
        assert len(list(db.scalars(select(Job))))==before


def test_generation_crossing_deadline_cannot_commit_and_worker_records_cause(tmp_path,monkeypatch):
    sessions,jid,sid=seeded(tmp_path)
    clock=[datetime.fromisoformat(END)-timedelta(seconds=1)]
    with sessions() as db:
        session=db.get(Record,sid)
        session.payload={**session.payload,'followup':{'status':'pending','source_revision':session.revision}}
        db.commit()
    monkeypatch.setattr('beta.followups.business_now',lambda:clock[0])
    class Fake:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield {'type':'text','text':'This should not commit after expiry'}
            clock[0]=datetime.fromisoformat(END)
    async def run(sessions,id):await reception(sessions,id,Fake)
    monkeypatch.setattr('beta.worker.reception',run)
    from beta.worker import _run_job
    asyncio.run(_run_job(sessions,jid))
    with sessions() as db:
        assert db.get(Job,jid).result['reason']=='followup_horizon_expired'
        assert db.get(Job,jid).status=='cancelled'
        assert db.get(Record,sid).payload['followup']['status']=='cancelled'
        assert len(list(db.scalars(select(Record).where(Record.owner==sid,Record.kind=='message'))))==1


def test_horizon_uses_release_policy_and_is_rechecked_after_restart(tmp_path):
    sessions,jid,sid=seeded(tmp_path)
    with sessions() as db:
        session=db.get(Record,sid);release=db.get(Record,session.payload['release_id'])
        release.payload={**release.payload,'config':{**release.payload['config'],
            'policy':{**release.payload['config']['policy'],'followup_horizon_days':3}}}
        db.commit()
    with frozen_business_time('2026-12-02T12:00:00+08:00'),sessions() as db:
        with pytest.raises(Superseded,match='followup_horizon_expired'):current(db,jid)


def test_historical_fixture_keeps_occurrence_time_and_rejects_naive_time(tmp_path):
    from beta.evaluation_fixtures import install_fixture, HistoryMessage
    sessions,jid,sid=seeded(tmp_path)
    with sessions() as db:
        s=db.get(Record,sid)
        install_fixture(db,s,{'history':[{'role':'user','content':'Earlier trip question','occurred_at':START}]})
        db.flush()
        assert not followup_window(db,s,{},datetime.fromisoformat(END))['allowed']
    with pytest.raises(ValueError,match='timezone'):
        HistoryMessage(role='user',content='hello',occurred_at='2026-11-28T12:00:00')
