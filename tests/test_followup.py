import asyncio
from datetime import timedelta
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.catalog import Catalog
from beta.domain import TripNeeds
from beta.db import factory,initialize,put,Job,Record,now
from beta.catalog_runtime import reception
from beta.worker import _run_job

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
            assert 'No new customer message' in system
            assert messages[-1]['role']=='user' and '我再考虑一下' in messages[-1]['content']
            yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"近期已邀请，无新资料"}'}
    asyncio.run(reception(s,jid,Fake))
    with s() as db:
        assert db.get(Job,jid).result['sent'] is False
        assert db.get(Record,sid).payload['followup']['status']=='waiting'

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
