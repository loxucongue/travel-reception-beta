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
