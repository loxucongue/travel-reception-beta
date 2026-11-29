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
        evaluation=db.get(Record,eid);evaluation.payload={**evaluation.payload,'digest':snapshot['digest']};db.commit()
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
