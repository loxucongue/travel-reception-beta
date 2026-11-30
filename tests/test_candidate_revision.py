from copy import deepcopy
from sqlalchemy import select
from beta.db import Record,Job,put
from beta.catalog_release import compile_catalog_release,default_configuration
from test_boundaries import env,client
from test_catalog_learning import proposal


def fixture(env):
    with env[1]() as db:
        release=put(db,'release',compile_catalog_release(default_configuration('c'),{}))
        annotation=put(db,'annotation',{'message_id':'m','scope':[],'route_ids':[],
            'snapshot':{'release':{'data':release.payload},'session':{'data':{'mode':'sales'}},
                        'events':[{'id':'m','kind':'message','data':{'role':'assistant','content':'A response to review'}}]}})
        data=proposal(category='communication',change_type='skill',scope=[],route_ids=[],replaces_facts={}).model_dump()
        candidate=put(db,'candidate',{'proposal':data,'status':'review_required','trial_release_id':'old-trial'},owner=annotation.id)
        db.commit();return candidate.id,candidate.revision,data


def test_revision_is_new_scoped_candidate_and_cannot_reuse_results(env):
    cid,revision,proposal=fixture(env)
    proposal['proposed_text']='Ask only the next useful question, without importing product facts.'
    body={'revision':revision,'proposal':proposal,'reason':'Separate the general method from product-specific facts.'}
    assert client(env,'annotator').post('/api/candidates/'+cid+'/revise',json=body).status_code==403
    c=client(env);bad=deepcopy(body);bad['proposal']['source_event_ids']=['invented']
    assert c.post('/api/candidates/'+cid+'/revise',json=bad).status_code==422
    response=c.post('/api/candidates/'+cid+'/revise',json=body)
    assert response.status_code==200,response.text
    new=response.json();assert new['id']!=cid and 'trial_release_id' not in new['data']
    assert 'approved_release_id' not in new['data'] and new['data']['revised_from']==cid
    assert c.post('/api/candidates/'+cid+'/revise',json=body).status_code==409
    assert c.post('/api/candidates/'+cid+'/approve').status_code==409
    with env[1]() as db:
        old=db.get(Record,cid)
        assert old.payload['proposal']['proposed_text']!=proposal['proposed_text']
        assert old.payload['status']=='superseded'
        jobs=list(db.scalars(select(Job).where(Job.owner==new['id'])))
        assert len(jobs)==1 and jobs[0].kind=='candidate_check'
        assert not list(db.scalars(select(Record).where(Record.kind=='deployment')))


def test_revision_cannot_expand_scope_or_bypass_annotation_conflict(env):
    cid,revision,data=fixture(env);c=client(env)
    body={'revision':revision,'proposal':data,'reason':'Review the suggested change without expanding scope.'}
    body['proposal']['scope']=['unselected destination']
    assert c.post('/api/candidates/'+cid+'/revise',json=body).status_code==422
    body['proposal']['scope']=[]
    with env[1]() as db:
        row=db.get(Record,cid);row.payload={**row.payload,'status':'conflict_review'};db.commit()
    assert c.post('/api/candidates/'+cid+'/revise',json=body).status_code==409


def test_queued_old_check_cannot_reactivate_superseded_candidate(env):
    from beta.learning import check_candidate
    cid,revision,data=fixture(env)
    with env[1]() as db:
        old=db.get(Record,cid);old.payload={**old.payload,'status':'superseded'}
        job=Job(kind='candidate_check',owner=cid,dedup_key='old-check',status='running',payload={})
        db.add(job);db.commit();jid=job.id
    check_candidate(env[1],jid)
    with env[1]() as db:
        assert db.get(Job,jid).status=='cancelled'
        assert db.get(Record,cid).payload['status']=='superseded'
        assert not list(db.scalars(select(Job).where(Job.kind=='evaluation')))


def test_review_comparison_uses_frozen_source_and_is_read_only(env):
    cid,revision,data=fixture(env)
    path='/api/candidates/'+cid+'/comparison'
    assert client(env,'annotator').get(path).status_code==403
    reviewer=client(env,'reviewer')
    with env[1]() as db:
        before=list(db.scalars(select(Record)))
        count=len(before)
    r=reviewer.get(path)
    assert r.status_code==200
    view=r.json()
    assert view['operation']=='add_scoped_method'
    assert view['service_modes']['sales']['proactive_contact'] is True
    assert set(view['service_modes'])=={'sales'}
    assert view['existing_skills']['discovery']['instructions']
    assert view['proposed_text']==data['proposed_text']
    assert view['evidence']['target_response']['id']=='m'
    assert view['evidence']['effective_service_mode']['id']=='sales'
    with env[1]() as db:
        assert len(list(db.scalars(select(Record))))==count
        assert db.get(Record,cid).revision==revision


def test_review_evidence_excludes_later_corrections_and_keeps_tool_failures(env):
    cid,_,_=fixture(env)
    with env[1]() as db:
        candidate=db.get(Record,cid);annotation=db.get(Record,candidate.owner)
        payload=deepcopy(annotation.payload)
        payload['snapshot']['events'].insert(0,{'id':'t','kind':'tool','data':{'name':'read_catalog','result':{'status':'missing_information'}}})
        payload['snapshot']['events'].append({'id':'later','kind':'message','data':{'role':'user','content':'Later correction'}})
        annotation.payload=payload;db.commit()
    response=client(env,'reviewer').get('/api/candidates/'+cid+'/comparison')
    assert response.status_code==200
    evidence=response.json()['evidence']
    assert [e['id'] for e in evidence['preceding_events']]==['t']
    assert evidence['evidence_boundary']['later_events_excluded']==1
    assert 'Later correction' not in str(evidence)


def test_missing_annotation_mode_does_not_fall_back_to_global(env):
    cid,_,_=fixture(env)
    with env[1]() as db:
        candidate=db.get(Record,cid)
        annotation=db.get(Record,candidate.owner)
        data=deepcopy(annotation.payload)
        del data['snapshot']['session']
        annotation.payload=data;db.commit()
    response=client(env,'reviewer').get('/api/candidates/'+cid+'/comparison')
    assert response.status_code==422
    assert 'frozen service mode' in response.json()['detail']


def test_missing_target_response_is_reported_as_invalid_evidence(env):
    cid,_,_=fixture(env)
    with env[1]() as db:
        candidate=db.get(Record,cid);annotation=db.get(Record,candidate.owner)
        data=deepcopy(annotation.payload);data['snapshot']['events']=[]
        annotation.payload=data;db.commit()
    response=client(env,'reviewer').get('/api/candidates/'+cid+'/comparison')
    assert response.status_code==422
    assert 'Annotated assistant response missing' in response.json()['detail']
