from copy import deepcopy
from uuid import uuid4
import io
import zipfile
import asyncio
import pytest
from sqlalchemy import select
from test_boundaries import env, client
from test_console_api import seed, create, act
from beta.db import Record, Job
from beta.console_imports import process_file, extract
from beta.worker import run_job


def test_isolated_canary_closes_without_changing_operator(env):
    from scripts.console_canary_identity import main
    c=client(env)
    username='console-canary-20261208-test'
    user=main({'action':'create','username':username,'password':'long-isolated-canary-password'})
    assert user['disabled'] is False
    assert main({'action':'close','username':username})['disabled'] is True
    assert c.get('/api/console/users').status_code==200
    with pytest.raises(AssertionError):main({'action':'close','username':'admin'})


def test_external_budget_allocation_is_bounded_and_idempotent(env):
    from scripts.apply_reserved_budget import apply
    from beta.db import factory, put
    _,sessions=factory()
    with sessions() as db:
        budget=db.get(Record,'model-budget')
        if budget:
            budget.payload={'approved':True,'reserved_cny':8.6,'limit_cny':9,'history':['retained']}
        else:
            put(db,'budget',{'approved':True,'reserved_cny':8.6,'limit_cny':9,'history':['retained']},id='model-budget')
        db.commit()
    allocation={'id':'allocation-test','purpose':'console-acceptance-20261208',
                'amount_cny':3,'local_reservation_id':'reserved-locally','local_task_ceiling_cny':319}
    result=apply(sessions,allocation)
    assert result['remote_ceiling_cny']==11.6
    assert apply(sessions,allocation)==result
    with sessions() as db:
        budget=db.get(Record,'model-budget').payload
        assert budget['reserved_cny']==8.6 and budget['history']==['retained']
    with pytest.raises(AssertionError):apply(sessions,{**allocation,'amount_cny':4})


def editor(c,env):
    r=c.post('/api/console/users',json={'username':'editor','role':'editor','password':'long-test-password','request_id':uuid4().hex})
    assert r.status_code==200,r.text
    return client(env,'editor')


def test_account_roles_and_revocation(env):
    c=client(env);e=editor(c,env);cat=seed(c)
    assert e.get('/api/console/catalogs').status_code==200
    assert e.get('/api/domain/catalog').status_code==200
    r,_=create(e,cat);r=act(e,r,'submit').json()
    assert act(e,r,'approve').status_code==403
    assert act(c,r,'approve').status_code==200
    assert e.get('/api/console/users').status_code==403
    users=c.get('/api/console/users').json();u=next(x for x in users if x['username']=='editor')
    assert 'password' not in str(users)
    assert c.put('/api/console/users/'+u['id'],json={'revision':u['revision'],'role':'editor','disabled':True,'request_id':uuid4().hex}).status_code==200
    assert e.get('/api/me').status_code==401
    admin=next(x for x in users if x['username']=='admin')
    assert c.put('/api/console/users/'+admin['id'],json={'revision':admin['revision'],'role':'annotator','request_id':uuid4().hex}).status_code==409


def test_new_object_review_and_duplicate_id(env):
    c=client(env);cat=seed(c)
    obj=c.get('/api/console/object-template',params={'catalog_id':cat['id'],'collection':'entities','name':'新路线','kind':'route'}).json()
    body={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'collection':'entities','item_id':obj['id'],'after':obj,'operation':'create','review_scope':'object','note':'新业务原件','request_id':uuid4().hex}
    r=c.post('/api/console/changes',json=body);assert r.status_code==200,r.text
    assert c.get('/api/console/changes/'+r.json()['id']).json()['current']=={}
    assert len(c.get('/api/console/catalogs/'+cat['id']).json()['data']['entities'])==1
    r=act(c,act(c,r.json(),'submit').json(),'approve');assert r.status_code==200,r.text
    latest=c.get('/api/console/catalogs/'+cat['id']).json()
    assert len(latest['data']['entities'])==2
    body.update(catalog_revision=latest['revision'],request_id=uuid4().hex)
    assert c.post('/api/console/changes',json=body).status_code==409


def test_all_history_pages_and_lifecycle(env):
    c=client(env);cat=seed(c)
    with env[1]() as db:
        from beta.db import put
        for n in range(207):put(db,'catalog_change',{'status':'draft','after':{'id':'r','summary':f'item-{n}'},'note':'history'},owner=cat['id'])
        db.commit()
    result=c.get('/api/console/change-search',params={'catalog_id':cat['id'],'offset':200,'limit':20}).json()
    assert result['total']==207 and len(result['items'])==7
    assert c.get('/api/console/change-search',params={'catalog_id':cat['id'],'q':'item-206'}).json()['total']==1


def batch(c,cat,name='batch'):
    r=c.post('/api/console/imports',json={'catalog_id':cat['id'],'name':name,'request_id':uuid4().hex})
    assert r.status_code==200,r.text
    return r.json()['id']


def upload(c,env,b,name,raw):
    r=c.post('/api/console/imports/'+b+'/files',params={'filename':name},content=raw,headers={'content-type':'application/octet-stream'})
    assert r.status_code==200,r.text
    with env[1]() as db:
        job=db.get(Job,r.json()['data']['job_id']);job.status='running';db.commit();jid=job.id
    asyncio.run(run_job(env[1],jid))
    return r.json()


def test_import_complete_lifecycle_isolated_candidate(env,tmp_path,monkeypatch):
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path/'blobs'))
    c=client(env);cat=seed(c);b=batch(c,cat)
    f=upload(c,env,b,'replacement.html',b'<h1>Hotel</h1><p>New hotel</p><script>alert(1)</script><img src="https://example.com/x.png">')
    detail=c.get('/api/console/imports/'+b).json();entry=detail['files'][0]['data']['results'][0]
    assert 'alert' not in entry['sections'][0]['text'] and entry['warnings']
    mapping={'file_id':f['id'],'entry':0,'section':0,'disposition':'fact','entity_id':'r','replace_fact_id':'f','name':'hotel'}
    body={'revision':detail['revision'],'mappings':[mapping],'note':'使用业务新原件','request_id':uuid4().hex}
    assert c.put('/api/console/imports/'+b+'/mapping',json=body).status_code==200
    again=client(env);detail=again.get('/api/console/imports/'+b).json();assert detail['data']['draft_mappings']==[mapping]
    body.update(revision=detail['revision'],catalog_revision=cat['revision'],request_id=uuid4().hex)
    made=again.post('/api/console/imports/'+b+'/build',json=body);assert made.status_code==200,made.text
    assert again.post('/api/console/imports/'+b+'/build',json=body).json()==made.json()
    new=again.get('/api/console/catalogs/'+made.json()['catalog_id']).json()
    assert new['data']['entities'][0]['facts'][0]['status']=='imported'
    assert 'New hotel' in new['data']['entities'][0]['facts'][0]['value']
    assert again.get('/api/console/catalogs/'+cat['id']).json()['data']['entities'][0]['facts'][0]['value']=='原酒店'
    assert made.json()['issues']==1
    assert again.get('/api/console/source-files/'+f['id']+'/download').content.startswith(b'<h1>')


def test_archive_each_file_outcome_and_traversal(tmp_path,monkeypatch):
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path/'blobs'))
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:
        z.writestr('one.txt','原文');z.writestr('unknown.bin',b'abc');z.writestr('empty.html','<script>bad()</script>')
    rows=extract(stream.getvalue(),'sources.zip')
    assert [r['status'] for r in rows]==['extracted','unsupported','empty']
    stream=io.BytesIO()
    with zipfile.ZipFile(stream,'w') as z:z.writestr('../escape.txt','no')
    with pytest.raises(ValueError,match='不安全'):extract(stream.getvalue(),'evil.zip')


def test_late_import_cannot_overwrite_retry(env,tmp_path,monkeypatch):
    import beta.console_imports as intake
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path/'blobs'))
    c=client(env);cat=seed(c);b=batch(c,cat)
    file=c.post('/api/console/imports/'+b+'/files',params={'filename':'source.txt'},content='来源'.encode()).json()
    old_id=file['data']['job_id']
    with env[1]() as db:db.get(Job,old_id).status='running';db.commit()
    original=intake.extract
    def interrupted(raw,name):
        with env[1]() as db:db.get(Job,old_id).status='interrupted';db.commit()
        assert c.post('/api/console/imports/'+b+'/retry/'+file['id']).status_code==200
        return original(raw,name)
    monkeypatch.setattr(intake,'extract',interrupted)
    process_file(env[1],old_id)
    current=c.get('/api/console/imports/'+b).json()['files'][0]
    assert current['job_status']=='queued' and 'results' not in current['data']
    new_id=current['data']['job_id'];assert new_id!=old_id
    monkeypatch.setattr(intake,'extract',original)
    with env[1]() as db:db.get(Job,new_id).status='running';db.commit()
    asyncio.run(run_job(env[1],new_id))
    assert c.get('/api/console/imports/'+b).json()['files'][0]['job_status']=='completed'


def test_import_no_omission_duplicate_or_cross_batch(env,tmp_path,monkeypatch):
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path/'blobs'));c=client(env);cat=seed(c);b=batch(c,cat)
    f=upload(c,env,b,'source.txt','业务内容'.encode())
    duplicate=c.post('/api/console/imports/'+b+'/files',params={'filename':'source.txt'},content='业务内容'.encode())
    assert duplicate.json()['id']==f['id']
    detail=c.get('/api/console/imports/'+b).json()
    m={'file_id':f['id'],'entry':0,'section':0,'disposition':'ignore'}
    body={'revision':detail['revision'],'catalog_revision':cat['revision'],'mappings':[m,m],'note':'explicit','request_id':uuid4().hex}
    assert c.post('/api/console/imports/'+b+'/build',json=body).status_code==422
    body['mappings']=[{**m,'file_id':'other'}];body['request_id']=uuid4().hex
    assert c.post('/api/console/imports/'+b+'/build',json=body).status_code==422


def test_issue_resolve_requires_current_review(env):
    c=client(env);cat=seed(c)
    with env[1]() as db:
        from beta.db import put
        manifest=put(db,'import_manifest',{'catalog_id':cat['id'],'decisions':[{'issue':'hotel'}]});db.commit();mid=manifest.id
    r,b=create(c,cat);b.update(source_issue={'manifest_id':mid,'index':0},request_id=uuid4().hex)
    r=c.post('/api/console/changes',json=b).json()
    body={'catalog_id':cat['id'],'catalog_revision':cat['revision'],'manifest_id':mid,'index':0,'action':'resolve','change_id':r['id'],'note':'已经核对','request_id':uuid4().hex}
    assert c.post('/api/console/issues',json=body).status_code==409
    r=act(c,act(c,r,'submit').json(),'approve').json();cat=c.get('/api/console/catalogs/'+cat['id']).json();body.update(catalog_revision=cat['revision'],request_id=uuid4().hex)
    assert c.post('/api/console/issues',json=body).status_code==200
    assert c.get('/api/console/issues',params={'catalog_id':cat['id']}).json()[0]['effective_status']=='resolve'
    b['catalog_revision']=cat['revision'];b['after']=deepcopy(cat['data']['entities'][0]);b['after']['summary']='后续改变';b['request_id']=uuid4().hex
    next_change=c.post('/api/console/changes',json=b).json();act(c,act(c,next_change,'submit').json(),'approve')
    assert c.get('/api/console/issues',params={'catalog_id':cat['id']}).json()[0]['effective_status']=='reopened'
