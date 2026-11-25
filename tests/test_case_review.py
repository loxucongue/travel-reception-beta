import copy
from sqlalchemy import select
from beta.db import Record,put
from test_boundaries import env,client

def test_review_retains_model_verdict_and_requires_evidence_and_role(env):
    bad={'case_id':'capacity','repeat':0,'dialogue':[{'input':'6 person tour?','output':'Up to 6 in a group.'}],
         'failure':None,'model_assessment':{'acceptable':False,'critical_failure':True,'explanation':'wrong judgement'}}
    failed={**copy.deepcopy(bad),'case_id':'timeout','dialogue':[],'failure':'TimeoutError'}
    with env[1]() as db:
        r=put(db,'evaluation',{'cases':[bad,failed],'complete_suite':True,'held_out_completed':True,'acceptance_rate':0,'critical_failures':2,'eligible':False,'business_review':'pending'})
        db.commit();rid=r.id;rev=r.revision
    path=f'/api/evaluations/{rid}/cases/review'
    body={'revision':rev,'case_id':'capacity','repeat':0,'acceptable':True,'critical_failure':False,'reason':'The answer describes product capacity, not confirmed customer party size.'}
    assert client(env,'annotator').post(path,json=body).status_code==403
    c=client(env,'reviewer');response=c.post(path,json=body);assert response.status_code==200,response.text
    value=response.json();p=value['data']
    assert p['cases'][0]['model_assessment']==bad['model_assessment']
    assert p['cases'][0]['human_assessment']['acceptable'] and p['critical_failures']==1
    assert p['automatic_critical_failures']==2 and not p['eligible']
    assert c.post(path,json=body).status_code==409
    assert c.post(path,json={**body,'revision':value['revision'],'case_id':'timeout'}).status_code==409
    assert c.post(f'/api/evaluations/{rid}/approve').status_code==409
    with env[1]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='evaluation_review',Record.owner==rid))))==1
