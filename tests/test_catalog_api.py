from test_boundaries import env, client
from beta.db import Record


def test_draft_compiles_single_catalog_snapshot(env):
    c=client(env)
    draft=c.post('/api/drafts').json()
    assert 'catalog_id' in draft['data']
    assert 'route_ids' not in draft['data']
    release=c.post('/api/drafts/'+draft['id']+'/compile')
    assert release.status_code==200, release.text
    snapshot=release.json()['data']
    assert snapshot['schema_version']==2
    assert 'search_catalog' in snapshot['config']['tools']
    assert 'read_route' not in snapshot['config']['tools']
    with env[1]() as db:
        catalog=db.get(Record,draft['data']['catalog_id'])
        catalog.payload={**catalog.payload,'entities':[{'id':'pending','kind':'route','names':{'zh':'候选'},
            'evidence':[{'source_id':'source','source_kind':'business_document'}], 'source_version':'v1'}]}
        db.commit()
    assert c.post('/api/drafts/'+draft['id']+'/compile').status_code==422
    trial=c.post('/api/drafts/'+draft['id']+'/compile?trial=true')
    assert trial.status_code==200
    assert c.post('/api/releases/'+trial.json()['id']+'/publish').status_code==409
    assert not snapshot['catalog']['entities']


def test_new_draft_edit_is_version_checked(env):
    c=client(env);d=c.post('/api/drafts').json()
    data={**d['data'],'identity':'New identity'}
    body={'revision':d['revision'],'data':data}
    assert c.put('/api/drafts/'+d['id'],json=body).status_code==200
    assert c.put('/api/drafts/'+d['id'],json=body).status_code==409


def test_catalog_content_edit_revokes_nested_approval(env):
    c=client(env)
    data={'entities':[{'id':'r','kind':'route','names':{'zh':'西藏'},'source_version':'v1',
        'status':'approved','evidence':[{'source_id':'s','source_kind':'business_document'}],
        'facts':[{'id':'f','key':'hotel','value':'Original','audience':'customer','status':'approved',
                  'evidence':[{'source_id':'s','source_kind':'business_document'}]}]}]}
    created=c.post('/api/domain/catalog',json={'data':data}).json()
    edited=created['data'];edited['entities'][0]['facts'][0]['value']='Changed'
    response=c.put('/api/domain/catalog/'+created['id'],json={'revision':created['revision'],'data':edited})
    assert response.status_code==200
    entity=response.json()['data']['entities'][0]
    assert entity['status']=='imported' and entity['facts'][0]['status']=='imported'
    assert c.put('/api/domain/catalog/'+created['id'],json={'revision':created['revision'],'data':edited}).status_code==409
