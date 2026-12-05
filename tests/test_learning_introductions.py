import copy
import pytest
from test_boundaries import env
from beta.catalog_release import compile_catalog_release
from beta.catalog_service import CatalogService
from beta.learning import compile_improvement,improvement_review
from test_catalog_learning import base,proposal


def source():
    result=base();graph=result['catalog']
    graph['entities'].append(copy.deepcopy(graph['entities'][0]))
    graph['entities'][1]['id']='other'
    # Product-local IDs may coincide; another product must not be changed.
    for product in ['r','other']:
        graph['introductions'].append({'id':'intro-'+product,'product_id':product,'version':'old',
            'service_modes':['sales'],'status':'approved','evidence':[{'source_id':'doc','source_kind':'business_document'}],
            'items':[{'id':'hotel','kind':'fact','reference_id':'f'}]})
    return compile_catalog_release(result['config'],graph,trial=True)


def test_knowledge_correction_updates_introduction_and_read_without_touching_original():
    original=source();before=copy.deepcopy(original)
    result=compile_improvement(original,proposal(),'annotation','candidate',mode='sales')
    assert original==before
    service=CatalogService(result['catalog'],mode='sales')
    assert service.read(['r'],['hotel'])['items'][0]['facts'][0]['value']=='Corrected hotel'
    assert service.introduce(['r'])['items'][0]['value']=='Corrected hotel'
    assert service.introduce(['other'])['items'][0]['value']=='Old hotel'
    old,new=original['catalog']['introductions'][0],result['catalog']['introductions'][0]
    assert old['version']!=new['version'] and new['items'][0]['id']==old['items'][0]['id']
    assert result['catalog']['introductions'][1]==original['catalog']['introductions'][1]
    assert result['trial_only']
    review=improvement_review(original,proposal(),mode='sales')
    assert review['products'][0]['affected_introductions'][0]['items']==[
        {'id':'hotel','position':1,'reference_id':'f'}]


def test_repeated_correction_tracks_current_reference_and_old_versions_remain_usable():
    old=source()
    first=compile_improvement(old,proposal(),'a','one',mode='sales')
    second=compile_improvement(first,proposal(replaces_facts={'r':['one:r']},proposed_text='Third hotel'),'a','two',mode='sales')
    assert len({r['catalog']['introductions'][0]['version'] for r in [old,first,second]})==3
    for release,expected in [(old,'Old hotel'),(first,'Corrected hotel'),(second,'Third hotel')]:
        assert CatalogService(release['catalog'],mode='sales').introduce(['r'])['items'][0]['value']==expected


def test_method_change_leaves_product_introductions_unchanged():
    original=source()
    p=proposal(category='communication',change_type='case',replaces_facts={})
    result=compile_improvement(original,p,'a','c',mode='sales')
    assert result['catalog']==original['catalog']
    assert improvement_review(original,p,mode='sales')['products'][0]['affected_introductions']==[]


def test_failed_multi_product_correction_does_not_partially_update_introductions():
    original=source();before=copy.deepcopy(original)
    p=proposal(route_ids=['r','other'],replaces_facts={'r':['f'],'other':['missing']})
    with pytest.raises(ValueError):compile_improvement(original,p,'a','c',mode='sales')
    assert original==before


def test_real_catalogue_fact_correction_preserves_order_images_prices_and_other_products():
    from scripts.lifecycle_catalog import lifecycle_catalog
    from beta.catalog_release import default_configuration
    graph,_=lifecycle_catalog();original=compile_catalog_release(default_configuration('real-catalog-probe'),graph,trial=True)
    product='peach_11d_2027'
    fact=next(f for e in graph.entities if e.id==product for f in e.facts if f.key=='hotel' and f.status=='approved')
    p=proposal(route_ids=[product],replaces_facts={product:[fact.id]},proposed_text=fact.value+'（隔离测试修订）')
    result=compile_improvement(original,p,'test-only','test-only',mode='sales')
    assert result['catalog']['prices']==original['catalog']['prices']
    for old,new in zip(original['catalog']['introductions'],result['catalog']['introductions']):
        if old['product_id']!=product:assert new==old;continue
        assert [(i['id'],i['kind']) for i in old['items']]==[(i['id'],i['kind']) for i in new['items']]
        assert [i for i in old['items'] if i['kind']=='material']==[i for i in new['items'] if i['kind']=='material']
    service=CatalogService(result['catalog'],mode='sales')
    assert p.proposed_text in [i.get('value') for i in service.introduce([product])['items']]


def test_candidate_check_queues_both_versions_with_updated_introduction(env):
    from sqlalchemy import select
    from beta.db import Record,Job,put,public
    from beta.learning import check_candidate
    with env[1]() as db:
        release=put(db,'release',source())
        user=put(db,'message',{'role':'user','content':'Which hotel?'})
        answer=put(db,'message',{'role':'assistant','content':'Old hotel'})
        annotation=put(db,'annotation',{'message_id':answer.id,'reason':'Wrong hotel','expected':'Corrected hotel',
            'rating':'problem','scope':['西藏'],'route_ids':['r'],
            'snapshot':{'release':public(release),'session':{'data':{'mode':'sales'}},
                        'events':[public(user),public(answer)]}})
        candidate=put(db,'candidate',{'proposal':proposal().model_dump(),'status':'awaiting_evaluation'},owner=annotation.id)
        job=Job(kind='candidate_check',owner=candidate.id,dedup_key='introduction-check',status='running',payload={})
        db.add(job);db.commit();jid,cid,baseid=job.id,candidate.id,release.id
    check_candidate(env[1],jid)
    with env[1]() as db:
        candidate=db.get(Record,cid)
        assert candidate.payload['status']=='evaluation_required'
        trial=db.get(Record,candidate.payload['trial_release_id'])
        assert CatalogService(trial.payload['catalog'],mode='sales').introduce(['r'])['items'][0]['value']=='Corrected hotel'
        jobs=list(db.scalars(select(Job).where(Job.kind=='evaluation',Job.owner==cid)))
        assert {j.payload['release_id'] for j in jobs}=={baseid,trial.id}
        assert len(jobs)==2 and all(j.status=='queued' for j in jobs)
