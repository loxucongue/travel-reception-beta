import asyncio
import json
from datetime import timedelta

import pytest
from sqlalchemy import select

from beta.config import compile_release, seed_config
from beta.db import Base, Job, Record, factory, now, put
from beta.execution_guard import Superseded
from beta.catalog_runtime import reception
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog import Catalog
from beta.domain import TripNeeds
from beta.tools import Tools


@pytest.fixture
def store(tmp_path):
    engine, sessions = factory('sqlite:///' + str(tmp_path/'runtime.db'))
    Base.metadata.create_all(engine)
    return sessions


def setup(store):
    with store() as db:
        r=put(db,'release',compile_catalog_release(default_configuration('catalog'),Catalog().model_dump(mode='json'),trial=True))
        trip=put(db,'trip',TripNeeds(customer_id='test').model_dump(mode='json'))
        s=put(db,'session',{'mode':'sales','release_id':r.id,'trip_id':trip.id})
        m=put(db,'message',{'role':'user','content':'hello'},owner=s.id)
        j=Job(kind='reception',dedup_key='one',owner=s.id,status='running',payload={'revision':s.revision,'message_id':m.id})
        db.add(j);db.commit()
        return s.id,j.id


def test_new_turn_during_generation_discards_answer(store):
    sid,jid=setup(store)
    class Provider:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield {'type':'text','text':'draft'}
            with store() as db:
                s=db.get(Record,sid);s.revision+=1;db.commit()
            yield {'type':'text','text':'obsolete'}
    with pytest.raises(Superseded):
        asyncio.run(reception(store,jid,Provider))
    with store() as db:
        assert not any(m.payload.get('role')=='assistant' for m in db.scalars(select(Record).where(Record.owner==sid)))


@pytest.mark.parametrize('party,group,date_value',[(1,'private','2027-01-01'),(3,'shared','2027-01-01'),(3,'private','2028-01-01')])
def test_quote_rejects_inapplicable_data(store,party,group,date_value):
    with store() as db:
        cfg=seed_config();cfg['knowledge_ids']=['price']
        k={'id':'price','data':{'title':'北京标准团价','destinations':['北京'],'status':'approved','source':'approved table',
             'price':{'group_type':'private','min_people':2,'max_people':6,'valid_from':'2027-01-01','valid_until':'2027-12-31','currency':'CNY','amount':1000}}}
        s=put(db,'session',{'mode':'zh_sales','seen_knowledge':['price'],'read_knowledge':['price']})
        t=Tools(db,s,compile_release(cfg,[k]))
        assert t.execute('quote',{'id':'price','party_size':party,'group_type':group,'date':date_value},'q')['status']=='blocked'


def test_quote_requires_read_and_boolean_is_not_person_count(store):
    with store() as db:
        s=put(db,'session',{'mode':'zh_sales'})
        t=Tools(db,s,compile_release(seed_config(),[]))
        assert t.execute('quote',{'id':'x','party_size':True,'group_type':'private','date':'2027-01-01'},'q')['status']=='error'


def test_untrusted_other_session_evidence_rejected(store):
    with store() as db:
        a=put(db,'session',{'mode':'zh_sales'});b=put(db,'session',{'mode':'zh_sales'})
        m=put(db,'message',{'role':'user','content':'two'},owner=b.id)
        result=Tools(db,a,compile_release(seed_config(),[])).execute('remember_need',{'key':'party','value':'2','status':'known','source_id':m.id,'quote':'two'},'call')
        assert result['status']=='blocked' and not a.payload.get('needs')


@pytest.mark.parametrize('due',['2020-01-01T00:00:00+08:00','2030-01-01T00:00:00'])
def test_followup_invalid_time(store,due):
    with store() as db:
        s=put(db,'session',{'mode':'zh_sales'})
        result=Tools(db,s,compile_release(seed_config(),[])).execute('schedule_followup',{'purpose':'value_followup','due_at':due},'call')
        assert result['status']=='blocked'


def test_expired_knowledge_cannot_compile():
    cfg=seed_config();cfg['knowledge_ids']=['old']
    with pytest.raises(ValueError):
        compile_release(cfg,[{'id':'old','data':{'status':'approved','source':'historical','valid_until':'2000-01-01'}}])


def test_learning_conflict_blocks_model(store):
    from beta.learning import learn
    with store() as db:
        r=put(db,'release',compile_release(seed_config(),[]))
        base={'message_id':'same','scope':['北京'],'snapshot':{'release':{'data':r.payload}},'rating':'problem','expected':'A'}
        a=put(db,'annotation',base)
        put(db,'annotation',{**base,'expected':'B'})
        j=Job(kind='learning',dedup_key='learn',owner=a.id,status='running',payload={});db.add(j);db.commit();id=j.id
    def forbidden(_):raise AssertionError('Conflicting annotations must not call a model')
    asyncio.run(learn(store,id,forbidden))
    with store() as db:
        j=db.get(Job,id);assert j.status=='blocked'
        assert db.get(Record,j.result['candidate_id']).payload['status']=='conflict_review'


def test_suite_meets_declared_size_and_unicode():
    from pathlib import Path
    suite=json.loads(Path('beta/scenarios.json').read_text(encoding='utf8'))
    assert len(suite)>=40
    assert sum(len(c['turns'])>1 for c in suite)>=12
    assert suite[0]['name']=='广告容量'
    assert any(c['held_out'] for c in suite)


@pytest.mark.parametrize('change', ['handoff', 'cancel', 'delete_session'])
def test_execution_change_during_generation_prevents_answer(store, change):
    sid, jid = setup(store)
    class Provider:
        def __init__(self, _): pass
        async def stream(self, *args):
            yield {'type': 'text', 'text': 'draft'}
            with store() as db:
                session = db.get(Record, sid)
                if change == 'handoff':
                    session.payload = {**session.payload, 'handoff': 'operator took over'}
                elif change == 'cancel':
                    db.get(Job, jid).status = 'cancelled'
                else:
                    db.delete(session)
                db.commit()
            yield {'type': 'text', 'text': 'must not commit'}
    with pytest.raises(Superseded):
        asyncio.run(reception(store, jid, Provider))
    with store() as db:
        assert not any(r.payload.get('role') == 'assistant' for r in db.scalars(select(Record).where(Record.owner == sid)))


def test_worker_closes_superseded_job(store, monkeypatch):
    from beta import worker
    sid, jid = setup(store)
    async def obsolete(*args):
        raise Superseded()
    monkeypatch.setattr(worker, 'reception', obsolete)
    asyncio.run(worker._run_job(store, jid))
    with store() as db:
        assert db.get(Job, jid).status == 'cancelled'
        assert db.get(Job, jid).result['sent'] is False


@pytest.mark.parametrize('ending', ['cancel', 'handoff', 'limit'])
def test_tool_progress_never_becomes_customer_reply_on_incomplete_turn(store, ending):
    sid,jid=setup(store)
    with store() as db:
        session=db.get(Record,sid)
        release=db.get(Record,session.payload['release_id'])
        payload=json.loads(json.dumps(release.payload))
        payload['config']['policy']['max_rounds']=1 if ending=='limit' else 2
        release.payload=payload;db.commit()
    class Provider:
        def __init__(self,_):self.round=0
        async def stream(self,*args):
            self.round+=1
            if self.round==1:
                yield {'type':'text','text':'Checking available records.'}
                yield {'type':'tool','id':'search','name':'search_catalog','arguments':'{"query":"Tibet"}'}
            else:
                with store() as db:
                    if ending=='cancel':db.get(Job,jid).status='cancelled'
                    else:
                        session=db.get(Record,sid)
                        session.payload={**session.payload,'handoff':'operator'}
                    db.commit()
                yield {'type':'text','text':'Obsolete final answer'}
    with pytest.raises(ValueError if ending=='limit' else Superseded):
        asyncio.run(reception(store,jid,Provider))
    with store() as db:
        records=list(db.scalars(select(Record).where(Record.owner==sid)))
        assert not any(r.kind=='message' and r.payload.get('role')=='assistant' for r in records)
        assert [r.payload['content'] for r in records if r.kind=='progress']==['Checking available records.']
