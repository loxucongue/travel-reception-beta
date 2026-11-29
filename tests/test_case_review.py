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
    assert c.post(f'/api/evaluations/{rid}/approve',json={'revision':value['revision']}).status_code==409
    with env[1]() as db:
        assert len(list(db.scalars(select(Record).where(Record.kind=='evaluation_review',Record.owner==rid))))==1


def test_evaluation_approval_rejects_stale_review_and_records_exact_revision(env):
    good={'case_id':'one','repeat':0,'dialogue':[{'input':'Question','output':'Answer'}],
        'failure':None,'model_assessment':{'acceptable':True,'critical_failure':False}}
    with env[1]() as db:
        r=put(db,'evaluation',{'cases':[good],'complete_suite':True,'held_out_completed':True,
            'acceptance_rate':1,'critical_failures':0,'digest':'fixed-release','eligible':False})
        db.commit();rid=r.id;revision=r.revision
    c=client(env,'reviewer');url=f'/api/evaluations/{rid}/approve'
    assert c.post(url).status_code==422
    review={'revision':revision,'case_id':'one','repeat':0,'acceptable':False,
        'critical_failure':True,'reason':'The response makes an unsupported product promise.'}
    changed=c.post(f'/api/evaluations/{rid}/cases/review',json=review)
    assert changed.status_code==200
    assert c.post(url,json={'revision':revision}).status_code==409
    latest=changed.json()['revision']
    assert c.post(url,json={'revision':latest}).status_code==409
    corrected=c.post(f'/api/evaluations/{rid}/cases/review',json={**review,'revision':latest,
        'acceptable':True,'critical_failure':False,'reason':'Rechecked the supplied evidence; the answer is supported.'})
    assert corrected.status_code==200
    latest=corrected.json()['revision']
    assert client(env,'annotator').post(url,json={'revision':latest}).status_code==403
    approved=c.post(url,json={'revision':latest})
    assert approved.status_code==200
    assert approved.json()['revision']==latest+1
    assert c.post(url,json={'revision':latest}).status_code==409
    with env[1]() as db:
        audits=[a.payload for a in db.scalars(select(Record).where(Record.kind=='audit'))
            if a.payload.get('action')=='evaluation_approved']
        assert len(audits)==1 and audits[0]['source_revision']==latest
        assert audits[0]['digest']=='fixed-release'
