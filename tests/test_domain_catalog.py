import copy,json
from pathlib import Path
import pytest
from beta.domain import Claim,TripNeeds,Evidence,Offer,Route
from beta.catalog_import import normalize_route,build_catalog
from beta.price_import import extract_offers
from beta.catalog_release import compile_catalog_release,default_configuration
from beta.db import Base,Record,factory,put
from test_boundaries import env,client,create_session


def test_customer_composition_and_purchase_mode_are_independent():
    evidence=Evidence(source_id='m1',source_kind='customer_event',quote='我们一家三口想包团')
    trip=TripNeeds(customer_id='c',travel_party=Claim(value='family',state='known',evidence=[evidence]),
        service_mode=Claim(value='private',state='known',evidence=[evidence]))
    assert trip.travel_party.value=='family' and trip.service_mode.value=='private'
    assert trip.current_priority.state=='unknown' and not trip.discussing_routes
    with pytest.raises(ValueError):Claim(value=6,state='known')


def test_all_current_routes_are_structurally_migrated(tmp_path):
    catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
    result=build_catalog('seed/legacy',catalog['enabled_route_ids'],tmp_path/'catalog.json')
    assert not result['missing_routes']
    for r in result['routes']:
        source=json.loads((Path('seed/legacy')/r['source']['source_id']).read_text(encoding='utf8'))
        assert len(r['facts'])==len(source.get('knowledge_facts',[]))
        assert len(r['modules'])==len(source.get('content_groups',{}))
        assert len(r['scenarios'])==len(source.get('fixed_answers',[]))
        assert 'ai_guidance' in r['archived_fields']
        assert r['status']=='imported'


def test_price_migration_preserves_years_discounts_and_winter_intersection():
    def prices(rid):
        path=Path('seed/legacy/1')/rid/'route-package.json'
        return extract_offers(json.loads(path.read_text(encoding='utf8')),normalize_route(path,'seed/legacy').source)
    winter=prices('tibet_winter_8d')
    assert all(str(p.valid_from)>='2026-12-15' and str(p.valid_until)<='2027-02-28' for p in winter)
    assert all(p.status=='imported' for p in winter)
    regular=[p for p in winter if not p.conditions.get('fixed_departure')]
    assert all(['02-01','02-16'] in p.conditions['holiday_ranges'] for p in regular)
    peach=prices('peach_11d_2027')
    assert next(p for p in peach if p.party_min==4 and p.service_mode=='shared').per_person=='12580'
    assert next(p for p in peach if p.party_min==4 and p.service_mode=='private').per_person=='12980'
    assert not any(p.party_min==5 and p.service_mode=='private' for p in peach)
    assert all(p.valid_from.year==2027 for p in peach)


def test_route_snapshot_is_immutable_and_imported_is_not_approved():
    graph=json.loads(Path('seed/tibet-v2/catalog.json').read_text(encoding='utf8'))
    cfg=default_configuration('catalog')
    with pytest.raises(ValueError,match='Unreviewed'):
        compile_catalog_release(cfg,graph)
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    original=snapshot['catalog']['entities'][0]['names'].copy()
    graph['entities'][0]['names']={'en':'changed'}
    assert snapshot['catalog']['entities'][0]['names']==original
    assert snapshot['trial_only'] is True
    route=next(e for e in graph['entities'] if e['kind']=='route')
    route['module_ids']=['absent']
    with pytest.raises(ValueError,match='reference'):
        compile_catalog_release(cfg,graph,trial=True)


def test_catalog_edit_roles_revisions_and_reviews(env):
    c=client(env);a=client(env,'annotator')
    assert c.get('/api/domain/schemas').status_code==200
    r={'entities':[{'id':'route','kind':'route','names':{'zh':'西藏'},'source_version':'v1',
        'evidence':[{'source_id':'source','source_kind':'business_document'}],
        'facts':[{'id':'fact','key':'included','value':'Breakfast',
            'evidence':[{'source_id':'source','source_kind':'business_document'}]}]}]}
    assert a.post('/api/domain/catalog',json={'data':r}).status_code==403
    item=c.post('/api/domain/catalog',json={'data':r}).json()
    assert c.put('/api/domain/catalog/'+item['id'],json={'revision':0,'data':r}).status_code==409
    assert c.post('/api/domain/catalog/'+item['id']+'/review',json={'revision':1,'entity_id':'route',
        'decision':'approved','note':'cannot approve pending facts'}).status_code==409
    assert c.get('/api/domain/catalog?limit=1000').status_code==422



def test_product_document_cannot_establish_customer_party(env):
    c=client(env)
    customer=c.post('/api/domain/customer',json={'data':{}}).json()
    trip=TripNeeds(customer_id=customer['id'],party_size=Claim(value=6,state='known',evidence=[Evidence(source_id='advert',source_kind='legacy_release')]))
    assert c.post('/api/domain/trip',json={'data':trip.model_dump(mode='json')}).status_code==422


def test_executable_offer_requires_dates_and_amount():
    data={'id':'p','route_id':'r','title':'price','service_mode':'private','evidence':[{'source_id':'sheet','source_kind':'business_document'}]}
    assert Offer(**data).status=='imported'
    with pytest.raises(ValueError):Offer(**data,status='approved')
    for invalid in ('abc','NaN','Infinity','-1'):
        with pytest.raises(ValueError):Offer(**data,per_person=invalid)


def test_material_content_requires_auth_and_hash_not_editable_path(env,tmp_path,monkeypatch):
    import hashlib
    c=client(env);payload=b'isolated binary fixture';sha=hashlib.sha256(payload).hexdigest()
    monkeypatch.setenv('BETA_BLOB_ROOT',str(tmp_path))
    (tmp_path/sha).write_bytes(payload)
    item=c.post('/api/domain/catalog',json={'data':{'materials':[{'id':'picture','caption':'Example',
        'mime_type':'image/jpeg','sha256':sha,'blob_path':'../../secret',
        'evidence':[{'source_id':'business','source_kind':'business_document'}]}]}}).json()
    path='/api/domain/catalog/'+item['id']+'/materials/picture/preview'
    response=c.get(path)
    assert response.status_code==200 and response.content==payload
    assert response.headers['content-type']=='image/jpeg'
    (tmp_path/sha).write_bytes(b'changed')
    assert c.get(path).status_code==409
    c.post('/api/logout');assert c.get(path).status_code==401


def test_trip_updates_keep_evidence_history_and_reject_stale_overwrites(env):
    from beta.catalog_execution import CatalogExecutor
    c=client(env);_,release,session=create_session(c)
    with env[1]() as db:
        s=db.get(Record,session['id'])
        old=put(db,'message',{'role':'user','content':'We are two adults'},owner=s.id)
        db.flush()
        new=put(db,'message',{'role':'user','content':'Actually three people'},owner=s.id)
        db.flush()
        t=CatalogExecutor(db,s,release['data'],s.revision)
        args={'field':'party_size','topic':'','value':3,'state':'known','source_id':new.id,'quote':'three people'}
        assert t.execute('update_trip',args,'trip-new')['status']=='success'
        with pytest.raises(ValueError,match='Older evidence'):
            t.execute('update_trip',{**args,'value':2,'source_id':old.id,'quote':'two adults'},'trip-old')
        trip=db.get(Record,s.payload['trip_id'])
        assert trip.payload['party_size']['value']==3
        assert trip.payload['party_size']['evidence'][0]['source_id']==new.id
        with pytest.raises(ValueError,match='published route'):
            t.execute('update_trip',{**args,'field':'selected_route','value':'invented-route'},'bad-selection')
        db.commit()


def test_trip_and_customer_are_not_shared_between_unlinked_sessions(env):
    c=client(env);_,release,a=create_session(c)
    b=c.post('/api/sessions',json={'release_id':release['id'],'mode':'sales'}).json()
    assert a['data']['trip_id']!=b['data']['trip_id']
    linked=c.post('/api/sessions',json={'release_id':release['id'],'mode':'sales','trip_id':a['data']['trip_id']}).json()
    assert linked['data']['trip_id']==a['data']['trip_id']
    reader=client(env,'annotator')
    assert reader.get('/api/domain/customer').json()==[]
    assert reader.post('/api/sessions',json={'release_id':release['id'],'mode':'sales','trip_id':a['data']['trip_id']}).status_code==403
