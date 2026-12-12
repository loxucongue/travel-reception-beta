from hashlib import sha256
from sqlalchemy import select

from beta.catalog_release import compile_catalog_release,default_configuration
from beta.db import Record,put
from beta.readiness import Probe,inspect_catalog,valid_blob
from test_boundaries import env,client
from test_introduction import catalog

SAMPLE={'mode':'platform','language':'zh','as_of':'2026-12-12'}


def setup_catalog(env):
    with env[1]() as db:
        r=put(db,'catalog',catalog())
        cfg=default_configuration(r.id)
        draft=put(db,'draft',cfg)
        version=put(db,'release',compile_catalog_release(cfg,r.payload,trial=True))
        db.commit()
        return r.id,draft.id,version.id


def test_probe_version_auth_and_input(env):
    rid,did,vid=setup_catalog(env)
    url='/api/console/catalogs/'+rid+'/'
    a=client(env,'annotator')
    assert a.get(url+'versions').status_code==403
    assert a.post(url+'readiness/'+did,json=SAMPLE).status_code==403
    c=client(env,'reviewer')
    assert {r['id'] for r in c.get(url+'versions').json()}=={vid,did}
    def probe(version,**kw):
        return c.post(url+'readiness/'+version,json={**SAMPLE,**kw})
    assert probe(did,mode='other').status_code==422
    assert probe(did,children=3).status_code==422
    assert probe(did,departure='2025-01-01').status_code==422
    assert probe(setup_catalog(env)[1]).status_code==422
    assert probe(vid,mode='sales').json()['rows'][0]['intro']=='scope'
    assert probe(did).json()['rows'][0]['intro']=='available'
    with env[1]() as db:
        cat=db.get(Record,rid)
        cat.payload={**cat.payload,'introductions':[]}
        db.commit()
    assert probe(vid).json()['rows'][0]['intro']=='available'
    assert probe(did).json()['rows'][0]['intro']=='no_package'
    with env[1]() as db:
        assert not db.scalar(select(Record).where(Record.kind.in_(['presentation','session','tool','cost'])))


def test_intro_facts_show_direction_and_private_fields_never_appear(tmp_path):
    cfg=default_configuration('demo')
    data=catalog()
    a,b=data['entities'][0]['facts']
    a.update(key='included',value='Included')
    b.update(key='excluded',value='Not included')
    def row():
        return inspect_catalog(compile_catalog_release(cfg,data,trial=True),Probe(**SAMPLE),tmp_path)['rows'][0]
    assert [i['fact_key'] for i in row()['items']]==['excluded','included']
    assert not row()['invites']
    b.update(audience='internal',value='private price')
    assert 'private price' not in str(row())
    assert row()['intro']=='unavailable_item'
    cfg['tools'].remove('present')
    assert row()['intro']=='disabled'


def test_review_mode_change_then_recheck_without_changing_previous_release(env):
    from uuid import uuid4
    from test_console_api import act
    rid,did,vid=setup_catalog(env)
    c=client(env)
    path='/api/console/catalogs/'+rid
    def state(version):
        return c.post(path+'/readiness/'+version,json={**SAMPLE,'mode':'sales'}).json()['rows'][0]['intro']
    base=c.get(path).json()
    package=base['data']['introductions'][0]
    package['service_modes'].append('sales')
    change=c.post('/api/console/changes',json={
        'catalog_id':rid, 'catalog_revision':base['revision'], 'collection':'introductions',
        'item_id':package['id'], 'after':package,'request_id':uuid4().hex,'note':'已核对适用模式及介绍内容'})
    assert change.status_code==200,change.text
    assert state(did)=='scope'
    submitted=act(c,change.json(),'submit')
    assert submitted.status_code==200
    approved=act(c,submitted.json(),'approve')
    assert approved.status_code==200,approved.text
    assert state(did)=='available' and state(vid)=='scope'


def test_probe_blob_corruption(tmp_path):
    name=sha256(b'file').hexdigest()
    assert not valid_blob(tmp_path,name)
    (tmp_path/name).write_bytes(b'file')
    assert valid_blob(tmp_path,name)
    (tmp_path/name).write_bytes(b'wrong')
    assert not valid_blob(tmp_path,name)


def test_linked_external_media_and_market_scope_are_separate_from_intro(tmp_path):
    data=catalog()
    cfg=default_configuration('demo')
    route=data['entities'][0]
    evidence=route['evidence']
    route.update(destination_ids=['d'],material_ids=['photo','blocked','retired'])
    data['entities'].append(dict(id='d',kind='destination',names={'zh':'西藏','en':'Tibet'},
                                 status='approved',source_version='v1',evidence=evidence))
    route['facts'].append(dict(id='market',key='product_scope',value={'source_market':'Test region'},
                               status='approved',audience='customer',evidence=evidence))
    data['materials']=[dict(id=key,entity_ids=['r'],sha256=sha256(key.encode()).hexdigest(),blob_path='private',
                         mime_type='image/jpeg',caption=key,status=status,evidence=evidence,
                         usage_permission=dict(state='known',value=allowed,evidence=evidence))
                         for key,allowed,status in [('photo',True,'approved'),('blocked',False,'approved'),('retired',True,'retired')]]
    def probe(check):
        return inspect_catalog(compile_catalog_release(cfg,data,trial=True),
                               Probe(**SAMPLE,inspect_linked_media=check),tmp_path)
    plain=probe(False)
    row=plain['rows'][0]
    assert row['source_markets']==['Test region'] and row['destinations']=={'d':'西藏'}
    assert [m['id'] for m in row['linked_media']]==['photo']
    assert row['linked_media'][0]['integrity']=='unchecked' and plain['checked_blobs']==0
    failed=probe(True)
    assert failed['invalid_blobs']==1 and failed['rows'][0]['intro']=='available'
    assert failed['rows'][0]['linked_media'][0]['integrity']=='failed'
    (tmp_path/sha256(b'photo').hexdigest()).write_bytes(b'photo')
    assert probe(True)['rows'][0]['linked_media'][0]['integrity']=='valid'
    cfg['tools'].remove('read_catalog')
    assert not probe(True)['rows'][0]['linked_media']
