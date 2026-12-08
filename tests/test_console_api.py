from copy import deepcopy
from uuid import uuid4
import hashlib
from fastapi.testclient import TestClient
from beta.api import create_app
from beta.db import Record
from test_boundaries import env, client


def seed(c):
    data={'entities':[{'id':'r','kind':'route','names':{'zh':'测试线路'},'source_version':'v1',
          'evidence':[{'source_id':'原文','source_kind':'business_document','pointer':'p1'}],
          'facts':[{'id':'f','key':'hotel','value':'原酒店','audience':'customer',
                    'evidence':[{'source_id':'原文','source_kind':'business_document'}]}]}]}
    return c.post('/api/domain/catalog',json={'data':data}).json()


def create(c,cat):
    after=deepcopy(cat['data']['entities'][0]);after['summary']='修改概要'
    b={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'collection':'entities',
       'item_id':'r','after':after,'note':'核对业务原文','request_id':uuid4().hex}
    response=c.post('/api/console/changes',json=b)
    assert response.status_code==200,response.text
    return response.json(),b


def act(c,r,action,**kw):
    return c.post('/api/console/changes/'+r['id']+'/actions',json={
        'revision':r['revision'],'action':action,'note':'测试审核依据','request_id':uuid4().hex,**kw})


def test_console_auth_origin_and_private_data(env):
    assert TestClient(create_app(env[0])).get('/api/console/catalogs').status_code==401
    c=client(env);cat=seed(c)
    a=client(env,'annotator')
    assert a.get('/api/console/catalogs').status_code==403
    assert a.get('/api/console/catalogs/'+cat['id']).status_code==403
    assert a.get('/api/domain/catalog').status_code==403
    assert a.post('/api/console/changes',json=create(c,cat)[1]).status_code==403
    assert c.post('/api/console/changes',json=create(c,cat)[1],headers={'origin':'https://bad.invalid'}).status_code==403


def test_draft_review_idempotence_and_history(env):
    c=client(env);cat=seed(c);r,b=create(c,cat)
    assert c.post('/api/console/changes',json=b).json()['id']==r['id']
    assert c.get('/api/console/catalogs/'+cat['id']).json()['revision']==cat['revision']
    assert act(c,r,'approve').status_code==409
    r=act(c,r,'submit').json()
    body={'revision':r['revision'],'action':'approve','note':'已核对整条资料与全部事实','request_id':uuid4().hex}
    approved=c.post('/api/console/changes/'+r['id']+'/actions',json=body)
    assert approved.status_code==200,approved.text
    assert c.post('/api/console/changes/'+r['id']+'/actions',json=body).json()==approved.json()
    updated=c.get('/api/console/catalogs/'+cat['id']).json()
    assert updated['revision']==cat['revision']+1
    assert updated['data']['entities'][0]['summary']=='修改概要'
    assert updated['confirmations']['entities:r']['change_id']==r['id']
    assert not updated['manifests']
    with env[1]() as db:
        from sqlalchemy import select
        assert len(list(db.scalars(select(Record).where(Record.kind=='document_history'))))==1
        assert not list(db.scalars(select(Record).where(Record.kind=='deployment')))


def test_rejected_revision_stale_requests_and_cancel(env):
    c=client(env);cat=seed(c);r,_=create(c,cat);old=r
    r=act(c,r,'submit').json()
    assert act(c,old,'submit').status_code==409
    r=act(c,r,'reject').json()
    after=deepcopy(r['data']['after']);after['summary']='按审核意见修改'
    r=act(c,r,'revise',after=after).json()
    assert r['data']['status']=='draft' and len(r['data']['previous'])==1
    r=act(c,r,'submit').json();r=act(c,r,'cancel').json()
    assert act(c,r,'approve').status_code==409


def test_two_changes_cannot_overwrite_same_object(env):
    c=client(env);cat=seed(c);a,_=create(c,cat);b,_=create(c,cat)
    a=act(c,a,'submit').json();b=act(c,b,'submit').json()
    assert act(c,a,'approve').status_code==200
    assert act(c,b,'approve').status_code==409
    detail=c.get('/api/console/changes/'+b['id']).json()
    assert detail['conflict'] is True
    b=act(c,b,'rebase',after=detail['current']).json()
    assert b['data']['status']=='draft'
    assert b['data']['base_digest']!=cat.get('digest')


def test_request_id_cannot_be_reused_for_other_content(env):
    c=client(env);cat=seed(c);_,b=create(c,cat);b['note']='其他内容'
    assert c.post('/api/console/changes',json=b).status_code==409


def test_compilation_links_exact_release_without_publishing(env):
    c=client(env);cat=seed(c);r,_=create(c,cat)
    r=act(c,act(c,r,'submit').json(),'approve').json()
    d=c.post('/api/drafts').json();d['data']['catalog_id']=cat['id']
    assert c.put('/api/drafts/'+d['id'],json={'revision':d['revision'],'data':d['data']}).status_code==200
    b={'revision':r['revision'],'draft_id':d['id'],'trial':True,'request_id':uuid4().hex}
    result=c.post('/api/console/changes/'+r['id']+'/compile',json=b)
    assert result.status_code==200,result.text
    release=result.json()['release']
    assert c.post('/api/releases/'+release['id']+'/publish').status_code==409
    assert c.post('/api/console/changes/'+r['id']+'/compile',json=b).json()['release']['id']==release['id']
    # Restart the API; durable workflow and frozen snapshot remain usable.
    again=client(env)
    assert again.get('/api/console/changes/'+r['id']).json()['data']['releases']==[release['id']]
    assert release['data']['catalog']['entities'][0]['summary']=='修改概要'


def test_foreign_references_and_identity_rejected(env):
    c=client(env);cat=seed(c);_,b=create(c,cat)
    b['request_id']=uuid4().hex;b['after']['id']='other'
    assert c.post('/api/console/changes',json=b).status_code==422
    b['after']['id']='r';b['after']['module_ids']=['missing'];b['request_id']=uuid4().hex
    assert c.post('/api/console/changes',json=b).status_code==422


def test_business_values_and_original_sources_survive_review(env):
    c=client(env);cat=seed(c)
    after=deepcopy(cat['data']['entities'][0])
    after['facts'][0]['value']={'status':'房态需核实','description':'待核实'}
    after['facts'][0]['evidence']=[]
    after['overnight']={'state':'known','value':'已确认酒店','evidence':[]}
    r=c.post('/api/console/changes',json={'catalog_id':cat['id'],'catalog_revision':cat['revision'],
        'collection':'entities','item_id':'r','after':after,'note':'业务重新核对酒店资料', 'request_id':uuid4().hex})
    assert r.status_code==200,r.text
    r=act(c,act(c,r.json(),'submit').json(),'approve')
    assert r.status_code==200,r.text
    current=c.get('/api/console/catalogs/'+cat['id']).json()['data']['entities'][0]
    assert current['facts'][0]['value']['status']=='房态需核实'
    assert any(e['source_id']=='原文' for e in current['facts'][0]['evidence'])
    assert any(e['source_kind']=='operator_review' for e in current['overnight']['evidence'])


def test_material_linking_permission_file_integrity_and_atomicity(env,tmp_path,monkeypatch):
    c=client(env);cat=seed(c)
    raw=b'image fixture';sha=hashlib.sha256(raw).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path))
    data=deepcopy(cat['data']);data['materials']=[{'id':'m','sha256':sha,'blob_path':'original',
        'mime_type':'image/png','evidence':data['entities'][0]['evidence']}]
    cat=c.put('/api/domain/catalog/'+cat['id'],json={'revision':cat['revision'],'data':data}).json()
    m=deepcopy(cat['data']['materials'][0]);m['entity_ids']=['r'];m['usage_permission']={'state':'known','value':True,'evidence':[]}
    body={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'collection':'materials','item_id':'m',
          'after':m,'note':'原作者确认图片用途','request_id':uuid4().hex}
    r=c.post('/api/console/changes',json=body)
    assert r.status_code==200,r.text
    r=act(c,r.json(),'submit').json()
    assert act(c,r,'approve').status_code==409
    # Failure rolls back both the review and catalogue, including reverse references.
    assert c.get('/api/console/catalogs/'+cat['id']).json()['revision']==cat['revision']
    assert c.get('/api/console/changes/'+r['id']).json()['data']['status']=='submitted'
    (tmp_path/sha).write_bytes(raw)
    assert act(c,r,'approve').status_code==200
    current=c.get('/api/console/catalogs/'+cat['id']).json()
    assert current['data']['entities'][0]['material_ids']==['m']
    body['catalog_revision']=current['revision'];body['after']['blob_path']='other';body['request_id']=uuid4().hex
    assert c.post('/api/console/changes',json=body).status_code==422


def test_partial_review_does_not_approve_unread_facts_and_full_review_carries_forward(env):
    c=client(env);cat=seed(c);r,_=create(c,cat)
    r=act(c,act(c,r,'submit').json(),'approve').json()
    cat=c.get('/api/console/catalogs/'+cat['id']).json()
    assert cat['data']['entities'][0]['facts'][0]['status']=='imported'
    assert cat['confirmations']['entities:r']['scope']=='changed'
    body={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'collection':'entities','item_id':'r',
          'after':cat['data']['entities'][0],'note':'逐项核对原文及所有事实','request_id':uuid4().hex}
    assert c.post('/api/console/changes',json=body).status_code==422
    body['review_scope']='object';body['request_id']=uuid4().hex
    r=c.post('/api/console/changes',json=body).json()
    reviewer=client(env,'reviewer')
    r=act(reviewer,act(c,r,'submit').json(),'approve').json()
    cat=c.get('/api/console/catalogs/'+cat['id']).json()
    assert cat['confirmations']['entities:r']['scope']=='object'
    body['catalog_revision']=cat['revision'];body['after']=deepcopy(cat['data']['entities'][0])
    body['after']['summary']='第二次只修正简介';body['review_scope']='changed';body['request_id']=uuid4().hex
    r=c.post('/api/console/changes',json=body).json()
    r=act(reviewer,act(c,r,'submit').json(),'approve').json()
    assert r['data']['full_confirmation'] is True
    cat=c.get('/api/console/catalogs/'+cat['id']).json()
    assert cat['confirmations']['entities:r']['scope']=='object'
    assert cat['data']['entities'][0]['facts'][0]['status']=='approved'


def test_source_issue_scope_and_live_workflow_links(env):
    from beta.db import put
    c=client(env);cat=seed(c)
    with env[1]() as db:
        manifest=put(db,'import_manifest',{'catalog_id':cat['id'],'decisions':[{'issue':'供氧口径冲突','resolution':'待业务决定'}]})
        foreign=put(db,'import_manifest',{'catalog_id':'other','decisions':[{}]});db.commit()
    _,body=create(c,cat)
    body['request_id']=uuid4().hex;body['source_issue']={'manifest_id':foreign.id,'index':0}
    assert c.post('/api/console/changes',json=body).status_code==422
    body['request_id']=uuid4().hex;body['source_issue']={'manifest_id':manifest.id,'index':0}
    r=c.post('/api/console/changes',json=body).json()
    r=act(c,act(c,r,'submit').json(),'approve').json()
    issue=c.get('/api/console/catalogs/'+cat['id']).json()['issues'][0]
    assert issue['changes']==[{'id':r['id'],'status':'approved','item_id':'r'}]
    assert c.get('/api/console/changes/'+r['id']).json()['conflict'] is False


def test_price_calculation_is_decimal_and_bad_calculation_does_not_mutate(env):
    c=client(env);cat=seed(c);data=deepcopy(cat['data']);data['entities'][0]['supplier_id']='supplier'
    data['prices']=[{'id':'p','product_id':'r','supplier_id':'supplier','kind':'unknown','amount':'1',
                     'evidence':data['entities'][0]['evidence']}]
    cat=c.put('/api/domain/catalog/'+cat['id'],json={'revision':cat['revision'],'data':data}).json()
    after=deepcopy(cat['data']['prices'][0]);after['calculation']={'base_amount':'0.1','adjustments':[{'label':'费用','amount':'0.2'}], 'evidence':[]}
    body={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'collection':'prices','item_id':'p',
          'after':after,'note':'按已提供的金额计算','request_id':uuid4().hex}
    r=c.post('/api/console/changes',json=body)
    assert r.status_code==200,r.text
    assert r.json()['data']['after']['amount']=='0.3'
    assert c.get('/api/console/catalogs/'+cat['id']).json()['data']['prices'][0]['amount']=='1'
    body['request_id']=uuid4().hex;body['after']['calculation']['base_amount']='NaN'
    assert c.post('/api/console/changes',json=body).status_code==422


def test_saved_views_are_durable_private_and_idempotent(env):
    c=client(env);cat=seed(c)
    body={'name':'西藏待确认','page':'产品目录','catalog_id':cat['id'],'query':'西藏','filter':'pending','request_id':uuid4().hex}
    r=c.post('/api/console/views',json=body)
    assert r.status_code==200,r.text
    v=r.json()
    assert c.post('/api/console/views',json=body).json()['id']==v['id']
    assert client(env).get('/api/console/views').json()[0]['data']['query']=='西藏'
    other=client(env,'reviewer')
    assert other.get('/api/console/views').json()==[]
    assert other.delete('/api/console/views/'+v['id']).status_code==404
    assert client(env,'annotator').get('/api/console/views').status_code==403
    assert c.delete('/api/console/views/'+v['id']).status_code==200
    assert c.get('/api/console/views').json()==[]
