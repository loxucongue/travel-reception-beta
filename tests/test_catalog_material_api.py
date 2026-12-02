import hashlib
from test_boundaries import env, client
from beta.db import put


def test_frozen_catalog_asset_checks_approval_and_actual_bytes(env,tmp_path,monkeypatch):
    body=b'isolated image fixture';sha=hashlib.sha256(body).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path))
    (tmp_path/sha).write_bytes(body)
    with env[1]() as db:
        put(db,'release',{'schema_version':2,'catalog':{'materials':[{
            'id':'m','sha256':sha,'blob_path':'ignored-path','mime_type':'image/png',
            'location':{'state':'known','value':'test place','evidence':[{'source_id':'source','source_kind':'business_document'}]},
            'usage_permission':{'state':'known','value':True,'evidence':[{'source_id':'source','source_kind':'business_document'}]},
            'evidence':[{'source_id':'source','source_kind':'business_document'}], 'status':'approved'}]}},id='r')
        db.commit()
    c=client(env)
    url='/api/releases/r/materials/m/content'
    response=c.get(url)
    assert response.status_code==200 and response.content==body
    assert response.headers['content-type']=='image/png'
    (tmp_path/sha).write_bytes(b'corrupt')
    assert c.get(url).status_code==409


def test_material_preview_metadata_approval_and_revocation(env,tmp_path,monkeypatch):
    from test_catalog_review import create
    c=client(env,'reviewer');doc=create(c)
    body=b'review-only image';sha=hashlib.sha256(body).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path));(tmp_path/sha).write_bytes(body)
    doc['data']['materials']=[{'id':'m','sha256':sha,'blob_path':'ignored','mime_type':'image/png','entity_ids':['route'],
        'evidence':[{'source_id':'source','source_kind':'business_document'}]}]
    path='/api/domain/catalog/'+doc['id']
    doc=c.put(path,json={'revision':doc['revision'],'data':doc['data']}).json()
    asset=path+'/materials/m'
    assert c.get(asset+'/preview').content==body
    assert client(env,'annotator').get(asset+'/preview').status_code==403
    metadata={'revision':doc['revision'],'location':'Lhasa','season':'','usage_permission':None,'note':'Supplier document page 3'}
    doc=c.put(asset+'/metadata',json=metadata).json()
    assert doc['data']['materials'][0]['location']['evidence'][0]['source_kind']=='operator_review'
    assert doc['data']['materials'][0]['status']=='imported'
    review={'revision':doc['revision'],'decision':'approved','note':'Checked bytes and location'}
    assert c.post(asset+'/review',json=review).status_code==409
    doc=c.put(asset+'/metadata',json={**metadata,'revision':doc['revision'],'usage_permission':True}).json()
    approved=c.post(asset+'/review',json={**review,'revision':doc['revision']})
    assert approved.status_code==200
    doc=approved.json()
    assert doc['data']['materials'][0]['status']=='approved'
    assert c.put(asset+'/metadata',json=metadata).status_code==409
    changed=c.put(asset+'/metadata',json={**metadata,'revision':doc['revision'],'usage_permission':False}).json()
    assert changed['data']['materials'][0]['status']=='imported'
    assert c.post(asset+'/review',json={**review,'revision':changed['revision']}).status_code==409
    (tmp_path/sha).write_bytes(b'changed')
    assert c.get(asset+'/preview').status_code==409


def test_approved_reference_can_keep_location_unknown_but_not_permission(env,tmp_path,monkeypatch):
    from beta.catalog import Catalog,customer_catalog
    from beta.catalog_release import compile_catalog_release,default_configuration
    from datetime import date
    body=b'brochure-reference';sha=hashlib.sha256(body).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path));(tmp_path/sha).write_bytes(body)
    evidence={'source_id':'authorized-source','source_kind':'operator_review'}
    graph={'entities':[{'id':'r','kind':'route','names':{'en':'Trip'},'source_version':'1','status':'approved',
                       'material_ids':['m'],'evidence':[evidence]}],
           'materials':[{'id':'m','entity_ids':['r'],'sha256':sha,'blob_path':sha,'mime_type':'image/png',
                         'caption':'Product brochure','evidence':[evidence],'status':'approved',
                         'usage_permission':{'value':True,'state':'known','evidence':[evidence]}}]}
    frozen=compile_catalog_release(default_configuration('c'),graph)
    projected=customer_catalog(Catalog.model_validate(graph),date(2026,12,2))
    assert projected[0]['material_ids']==['m']
    assert projected[0]['material_references'][0]['location']['state']=='unknown'
    with env[1]() as db:put(db,'release',frozen,id='reference-release');db.commit()
    assert client(env).get('/api/releases/reference-release/materials/m/content').content==body
    graph['materials'][0]['usage_permission']['value']=False
    assert customer_catalog(Catalog.model_validate(graph),date(2026,12,2))[0]['material_ids']==[]
    import pytest
    with pytest.raises(ValueError,match='Unreviewed'):compile_catalog_release(default_configuration('c'),graph)
