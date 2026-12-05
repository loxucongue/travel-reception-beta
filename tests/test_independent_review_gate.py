import copy
import pytest
from beta.db import Record,put
from beta.evaluation_acceptance import reviewed_metrics,reviewed_pass
from test_boundaries import env,client


def seed(env,count=2):
    with env[1]() as db:
        r=put(db,'evaluation',{'complete_suite':True,'held_out_completed':True,'acceptance_rate':1,
            'critical_failures':0,'eligible':False,'business_review':'pending',
            'cases':[{'case_id':str(i),'repeat':0,'failure':None,'dialogue':[{'input':'Question','output':'Answer'}],
                'model_assessment':{'acceptable':True,'critical_failure':False}} for i in range(count)]})
        db.commit();return r.id


def review(c,id,revision,case='0',acceptable=True,critical=False):
    r=c.post(f'/api/evaluations/{id}/cases/review',json={'revision':revision,'case_id':case,'repeat':0,
        'acceptable':acceptable,'critical_failure':critical,'reason':'Independent inspection of the full dialogue and source facts.'})
    assert r.status_code==200,r.text
    return r.json()['revision']


def test_every_case_needs_review_even_if_all_model_scores_pass(env):
    id=seed(env);c=client(env,'reviewer');url=f'/api/evaluations/{id}/approve'
    assert c.post(url,json={'revision':1}).status_code==409
    revision=review(c,id,1)
    assert c.post(url,json={'revision':revision}).status_code==409
    revision=review(c,id,revision,'1')
    r=c.post(url,json={'revision':revision});assert r.status_code==200,r.text
    assert r.json()['data']['human_reviewed_cases']==2
    with env[1]() as db:assert reviewed_pass(db,db.get(Record,id))


@pytest.mark.parametrize('corruption',['foreign_review','wrong_case','wrong_verdict','missing_review','duplicate','missing_dialogue','failed'])
def test_aggregate_flags_and_unbound_review_cannot_authorize_release(env,corruption):
    id=seed(env,1);c=client(env,'reviewer');revision=review(c,id,1)
    with env[1]() as db:
        r=db.get(Record,id);p=copy.deepcopy(r.payload);case=p['cases'][0]
        audit=db.get(Record,case['human_assessment']['review_id'])
        if corruption=='foreign_review':audit.owner='another-evaluation'
        elif corruption=='wrong_case':audit.payload={**audit.payload,'case_id':'another-case'}
        elif corruption=='wrong_verdict':case['human_assessment']['critical_failure']=True
        elif corruption=='missing_review':case['human_assessment']['review_id']='absent'
        elif corruption=='duplicate':p['cases'].append(copy.deepcopy(case))
        elif corruption=='missing_dialogue':case['dialogue']=[]
        elif corruption=='failed':case['failure']='interrupted'
        r.payload={**p,'eligible':True,'business_review':'approved','critical_failures':0,'acceptance_rate':1};db.commit()
        assert not reviewed_pass(db,r)
        with pytest.raises(ValueError):reviewed_metrics(db,r)


def test_stale_aggregate_cannot_hide_reviewed_critical_failure(env):
    id=seed(env,1);c=client(env,'reviewer');revision=review(c,id,1,acceptable=False,critical=True)
    with env[1]() as db:
        r=db.get(Record,id);r.payload={**r.payload,'critical_failures':0,'acceptance_rate':1};db.commit()
    assert c.post(f'/api/evaluations/{id}/approve',json={'revision':revision}).status_code==409
