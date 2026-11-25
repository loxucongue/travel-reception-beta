import asyncio
from datetime import timedelta
from beta.config import compile_release,seed_config
from beta.db import factory,initialize,put,Job,Record,now
from beta.runtime import reception
from beta.worker import _run_job

def setup(tmp_path,mode='zh_sales'):
    e,s=factory('sqlite:///'+str(tmp_path/'f.db'));initialize(e)
    with s() as db:
        cfg=seed_config();cfg['policy']['quiet_start']=cfg['policy']['quiet_end']=0
        r=put(db,'release',compile_release(cfg,[]))
        c=put(db,'session',{'release_id':r.id,'mode':mode,'followup':{'status':'pending'}})
        put(db,'message',{'role':'user','content':'我再考虑一下'},owner=c.id)
        j=Job(kind='followup',dedup_key='f',owner=c.id,status='running',payload={'revision':c.revision,'purpose':'contact_invitation'})
        db.add(j);db.commit();return s,j.id,c.id

def test_followup_can_wait_without_committing_message(tmp_path):
    s,jid,sid=setup(tmp_path)
    class Fake:
        def __init__(self,_):pass
        async def stream(self,system,messages,*_):
            assert '客户没有新的发言' in messages[-1]['content']
            yield {'type':'tool','id':'w','name':'wait','arguments':'{"reason":"近期已邀请，无新资料"}'}
    asyncio.run(reception(s,jid,Fake))
    with s() as db:
        assert db.get(Job,jid).result['sent'] is False
        assert db.get(Record,sid).payload['followup']['status']=='waiting'

def test_english_mode_rechecks_policy_at_execution(tmp_path):
    s,jid,_=setup(tmp_path,'en_consultative')
    asyncio.run(_run_job(s,jid))
    with s() as db:assert db.get(Job,jid).status=='cancelled'

def test_new_customer_revision_cancels_due_task(tmp_path):
    s,jid,sid=setup(tmp_path)
    with s() as db:
        db.get(Record,sid).revision+=1;db.commit()
    asyncio.run(_run_job(s,jid))
    with s() as db:assert db.get(Job,jid).status=='cancelled'
