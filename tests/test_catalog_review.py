from sqlalchemy import select
from beta.db import Record
from test_boundaries import env, client


def create(c):
    return c.post('/api/domain/catalog',json={'data':{'entities':[{'id':'route','kind':'route',
        'names':{'zh':'Test'},'source_version':'v1','evidence':[{'source_id':'doc','source_kind':'business_document'}],
        'facts':[{'id':'fact','key':'included','value':'Breakfast','evidence':[{'source_id':'doc','source_kind':'business_document','quote':'Breakfast'}]}]}]}}).json()


def test_review_requires_facts_then_entity_and_preserves_audit(env):
    c=client(env,'reviewer');doc=create(c)
    body={'revision':doc['revision'],'entity_id':'route','decision':'approved','note':'Checked original supplier document'}
    path='/api/domain/catalog/'+doc['id']+'/review'
    assert c.post(path,json=body).status_code==409
    fact=c.post(path,json={**body,'fact_id':'fact'})
    assert fact.status_code==200
    assert fact.json()['data']['entities'][0]['status']=='imported'
    assert c.post(path,json=body).status_code==409
    approved=c.post(path,json={**body,'revision':fact.json()['revision']})
    assert approved.status_code==200
    assert approved.json()['data']['entities'][0]['status']=='approved'
    with env[1]() as db:
        audit=list(db.scalars(select(Record).where(Record.kind=='audit')))
        actions=[a.payload for a in audit if a.payload['action']=='catalog_review']
        assert len(actions)==2 and all(a['note']==body['note'] for a in actions)
        assert not list(db.scalars(select(Record).where(Record.kind=='deployment')))


def test_conflict_cannot_be_approved_without_edit_and_annotator_cannot_review(env):
    c=client(env);doc=create(c);path='/api/domain/catalog/'+doc['id']+'/review'
    body={'revision':doc['revision'],'entity_id':'route','fact_id':'fact','decision':'conflict','note':'Supplier sources disagree'}
    assert client(env,'annotator').post(path,json=body).status_code==403
    assert c.post(path,json={**body,'note':''}).status_code==422
    conflict=c.post(path,json=body).json()
    assert c.post(path,json={**body,'revision':conflict['revision'],'decision':'approved'}).status_code==409
    changed=conflict['data'];changed['entities'][0]['facts'][0]['value']='Corrected breakfast scope'
    edited=c.put('/api/domain/catalog/'+doc['id'],json={'revision':conflict['revision'],'data':changed}).json()
    assert edited['data']['entities'][0]['facts'][0]['status']=='imported'
    assert c.post(path,json={**body,'revision':edited['revision'],'decision':'approved'}).status_code==200


def test_generic_save_cannot_grant_approval(env):
    c=client(env);doc=create(c)
    data=doc['data'];data['entities'][0]['status']='approved';data['entities'][0]['facts'][0]['status']='approved'
    updated=c.put('/api/domain/catalog/'+doc['id'],json={'revision':doc['revision'],'data':data}).json()
    assert updated['data']['entities'][0]['status']=='imported'
    assert updated['data']['entities'][0]['facts'][0]['status']=='imported'
    created=c.post('/api/domain/catalog',json={'data':data}).json()
    assert created['data']['entities'][0]['status']=='imported'


def test_price_review_is_versioned_and_amount_edit_revokes_it(env):
    from test_catalog_v2 import price, entity
    c=client(env,'reviewer')
    data={'entities':[entity().model_dump(mode='json')],'prices':[price().model_dump(mode='json')]}
    doc=c.post('/api/domain/catalog',json={'data':data}).json()
    assert doc['data']['prices'][0]['status']=='imported'
    path='/api/domain/catalog/'+doc['id']+'/prices/retail/review'
    body={'revision':doc['revision'],'decision':'approved','note':'Confirmed dated retail source and conditions'}
    assert client(env,'annotator').post(path,json=body).status_code==403
    assert c.post(path,json={**body,'note':'  '}).status_code==422
    approved=c.post(path,json=body)
    assert approved.status_code==200
    assert approved.json()['data']['prices'][0]['status']=='approved'
    assert c.post(path,json=body).status_code==409
    changed=approved.json();changed['data']['prices'][0]['amount']='110'
    updated=c.put('/api/domain/catalog/'+doc['id'],json={'revision':changed['revision'],'data':changed['data']}).json()
    assert updated['data']['prices'][0]['status']=='imported'


def test_unknown_location_material_cannot_be_approved(env):
    c=client(env);doc=create(c)
    doc['data']['materials']=[{'id':'image','sha256':'a'*64,'blob_path':'ignored','mime_type':'image/jpeg',
        'entity_ids':['route'],'evidence':[{'source_id':'doc','source_kind':'business_document'}]}]
    doc=c.put('/api/domain/catalog/'+doc['id'],json={'revision':doc['revision'],'data':doc['data']}).json()
    result=c.post('/api/domain/catalog/'+doc['id']+'/materials/image/review',json={
        'revision':doc['revision'],'decision':'approved','note':'test'})
    assert result.status_code==409
    assert 'location' in result.json()['detail']
