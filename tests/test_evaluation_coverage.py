import asyncio,json
import pytest
from sqlalchemy import select
from beta.db import Job,Record,put
from beta.evaluation import evaluate
from test_boundaries import env

@pytest.mark.parametrize('repeats',[1,3])
def test_coverage_precedes_repetition_and_single_pass_cannot_publish(env,monkeypatch,repeats):
    import beta.evaluation as module
    import beta.route_scenarios
    cases=[{'id':'critical','mode':'zh_sales','turns':['first'],'rubric':'test','critical':True,'held_out':False},
           {'id':'normal','mode':'zh_sales','turns':['second'],'rubric':'test','critical':False,'held_out':True}]
    monkeypatch.setattr(beta.route_scenarios,'scenarios',lambda _:cases)
    async def reception(sessions,jid,provider_factory):
        with sessions() as db:
            job=db.get(Job,jid);message=put(db,'message',{'role':'assistant','content':'ok'},owner=job.owner)
            job.status='completed';job.result={'message_id':message.id};db.commit()
    monkeypatch.setattr(module,'reception',reception)
    class Judge:
        def __init__(self,_):pass
        async def stream(self,*args):
            yield {'type':'text','text':json.dumps({'acceptable':True,'critical_failure':False,'evidence':['test'],'explanation':'synthetic'})}
    with env[1]() as db:
        release=put(db,'release',{'digest':'test','routes':[{}],'config':{'provider':'test'},'knowledge':[]})
        job=Job(kind='evaluation',dedup_key='eval-'+str(repeats),owner=release.id,status='running',payload={'release_id':release.id,'critical_repeats':repeats})
        db.add(job);db.commit();jid=job.id
    asyncio.run(evaluate(env[1],jid,Judge))
    with env[1]() as db:
        rows=list(db.scalars(select(Record).where(Record.kind=='evaluation_case',Record.owner==jid).order_by(Record.created_at)))
        assert [(r.payload['case_id'],r.payload['repeat']) for r in rows][:2]==[('critical',0),('normal',0)]
        assert len(rows)==repeats+1
        result=db.get(Record,db.get(Job,jid).result['evaluation_id']).payload
        assert result['complete_suite']==(repeats==3)
        assert not result['eligible']
