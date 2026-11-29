from test_boundaries import env, client
from beta.db import Record, put
from beta.catalog_release import compile_catalog_release, default_configuration
from sqlalchemy import select


def test_promotion_requires_exact_trial_and_never_auto_deploys(env):
    cfg=default_configuration('catalog')
    cfg['scoped_methods']={'case':{'summary':'test method','instructions':'Ask about the guest priority',
        'entity_ids':['r'],'evidence':[{'source_id':'annotation','source_kind':'operator_review'}]}}
    graph={'entities':[{'id':'r','kind':'route','names':{'zh':'西藏'},'status':'approved',
        'source_version':'test','evidence':[{'source_id':'source','source_kind':'business_document'}]}]}
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    with env[1]() as db:
        trial=put(db,'release',snapshot)
        candidate=put(db,'candidate',{'status':'evaluation_required','trial_release_id':trial.id})
        evaluation=put(db,'evaluation',{'eligible':True,'digest':'wrong-version'},owner=trial.id)
        db.commit();cid=candidate.id;eid=evaluation.id;tid=trial.id
    c=client(env)
    assert c.post('/api/candidates/'+cid+'/approve').status_code==409
    with env[1]() as db:
        evaluation=db.get(Record,eid);evaluation.payload={**evaluation.payload,'digest':snapshot['digest'],'candidate_id':cid};db.commit()
    response=c.post('/api/candidates/'+cid+'/approve')
    assert response.status_code==200,response.text
    approved_id=response.json()['data']['approved_release_id']
    with env[1]() as db:
        approved=db.get(Record,approved_id)
        assert not approved.payload['trial_only']
        assert approved.payload['config']['scoped_methods']['case']['status']=='approved'
        assert db.get(Record,tid).payload['trial_only']
        assert not list(db.scalars(select(Record).where(Record.kind=='deployment')))
    assert c.post('/api/releases/'+approved_id+'/publish').status_code==409


def test_re_evaluating_promoted_candidate_keeps_original_cases(env,monkeypatch):
    from beta.db import Job
    monkeypatch.setattr('beta.providers.Provider',lambda _:object())
    with env[1]() as db:
        release=put(db,'release',{**compile_catalog_release(default_configuration('c'),{}),'candidate_id':'candidate'})
        db.commit();rid=release.id
    result=client(env).post('/api/releases/'+rid+'/evaluate')
    assert result.status_code==200
    with env[1]() as db:
        assert db.get(Job,result.json()['job_id']).payload['candidate_id']=='candidate'


def test_candidate_original_must_pass_and_matching_baseline_is_required(env):
    with env[1]() as db:
        base=put(db,'release',compile_catalog_release(default_configuration('c'),{}))
        candidate=put(db,'candidate',{'base_release_id':base.id,'proposal':{'validation_variants':[]}})
        trial=put(db,'release',{**base.payload,'candidate_id':candidate.id})
        cases=[{'case_id':'annotated-original','repeat':i,'failure':None,
                'model_assessment':{'acceptable':True,'critical_failure':False}} for i in range(3)]
        cases[0]['model_assessment']['acceptable']=False
        payload={'candidate_id':candidate.id,'digest':trial.payload['digest'],'complete_suite':True,
                 'held_out_completed':8,'critical_failures':0,'acceptance_rate':.99,'cases':cases,
                 'suite_digest':'same-suite','business_time':'same-clock','judge_provider':'same-judge'}
        result=put(db,'evaluation',payload,owner=trial.id)
        db.commit();eid=result.id;bid=base.id;cid=candidate.id
    c=client(env);url='/api/evaluations/'+eid+'/approve'
    assert c.post(url,json={'revision':1}).status_code==409
    with env[1]() as db:
        result=db.get(Record,eid)
        import copy
        data=copy.deepcopy(result.payload);data['cases'][0]['model_assessment']['acceptable']=True
        result.payload=data;db.commit()
    assert c.post(url,json={'revision':1}).status_code==409
    with env[1]() as db:
        base=db.get(Record,bid)
        baseline=put(db,'evaluation',{**data,'digest':base.payload['digest'],'suite_digest':'different-suite'},owner=bid)
        db.commit();baseline_id=baseline.id
    assert c.post(url,json={'revision':1}).status_code==409
    with env[1]() as db:
        baseline=db.get(Record,baseline_id)
        baseline.payload={**baseline.payload,'suite_digest':'same-suite'};db.commit()
    with env[1]() as db:
        result=db.get(Record,eid);complete=result.payload
        result.payload={**complete,'cases':complete['cases'][:2]};db.commit()
    assert c.post(url,json={'revision':1}).status_code==409
    with env[1]() as db:
        db.get(Record,eid).payload=complete;db.commit()
    assert c.post(url,json={'revision':1}).status_code==200
