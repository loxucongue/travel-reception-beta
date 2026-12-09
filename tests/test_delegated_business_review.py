"""Source-backed acceptance of the delegated Dec-8 review (private fixtures)."""
import hashlib
import json
from pathlib import Path

import pytest
from beta.catalog import Catalog
from beta.catalog_service import CatalogService
from beta.catalog_release import compile_catalog_release

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT/'private/quality-review-20261208'
pytestmark = pytest.mark.skipif(not (OUT/'catalog.json').exists(), reason='Private reviewed business corpus required')


@pytest.fixture(scope='module')
def reviewed():
    graph = json.loads((OUT/'catalog.json').read_text('utf8'))
    cfg = json.loads((OUT/'configuration.json').read_text('utf8'))
    ledger = json.loads((OUT/'review-ledger.json').read_text('utf8'))
    return Catalog.model_validate(graph), cfg, ledger


def test_all_original_records_preserved_and_reviewed(reviewed):
    graph, _, ledger = reviewed
    for name in ('entities', 'materials'):
        current = getattr(graph, name)
        assert {r.id for r in current} == {r['id'] for r in ledger['before'][name]}
        assert all(r.status in ('approved', 'retired') for r in current)
        original_pending = {r['id'] for r in ledger['before'][name] if r['status'] == 'imported'}
        assert original_pending <= {d['id'] for d in ledger['decisions']}


def test_material_links_are_reciprocal_and_originals_exist(reviewed):
    graph, _, _ = reviewed
    entities = {r.id: r for r in graph.entities}
    materials = {r.id: r for r in graph.materials}
    for m in graph.materials:
        assert hashlib.sha256((ROOT/'data/blobs'/m.sha256).read_bytes()).hexdigest() == m.sha256
        for eid in m.entity_ids:
            assert m.id in entities[eid].material_ids
        if m.status == 'approved':
            assert m.entity_ids and m.caption
    for e in graph.entities:
        for mid in e.material_ids:
            assert materials[mid].status == 'approved'
            assert e.id in materials[mid].entity_ids
    for intro in graph.introductions:
        for item in intro.items:
            if item.kind == 'material':
                assert materials[item.reference_id].status == 'approved'


def test_conflicting_poster_disabled_translations_keep_product_family(reviewed):
    graph, _, ledger = reviewed
    by_id = {m.id:m for m in graph.materials}
    decisions = {d['image_index']: d for d in ledger['decisions'] if 'image_index' in d}
    assert by_id[decisions[493]['id']].status == 'retired'
    for index, product in {494:'au-cn-b8',495:'au-cn-l8',496:'au-cn-p11',497:'au-cn-p9',498:'au-cn-w8'}.items():
        material = by_id[decisions[index]['id']]
        assert material.status == 'approved' and product in material.entity_ids
        assert not any(e.startswith('en-') for e in material.entity_ids)


def test_review_does_not_invent_tariffs_or_expose_original_instructions(reviewed):
    graph, _, ledger = reviewed
    assert [p.model_dump(mode='json') for p in graph.prices] == ledger['before']['prices']
    service = CatalogService(graph)
    for eid in ('3-s18-q13', '3-s18-q44', '3-s18-q45'):
        item = service.read([eid])['items'][0]
        assert item['facts']
        assert all(f['key'] in ('reviewed_reference', 'vehicle', 'contract_scope') for f in item['facts'])
    assert not service.quote('en-b8', '2027-04-01', 2, 0, 'private')['offers']


def test_destination_ideas_are_discoverable_as_experiences(reviewed):
    graph, _, _ = reviewed
    service = CatalogService(graph, mode='en_advisor')
    candidates = service.search('Chengdu culture pandas', ['experience', 'module'], [], {}, {}, limit=12)['matches']
    assert any(c['entity']['id']=='3-s18-q1' for c in candidates)
    item = service.read(['3-s18-q1'], ['materials'])['items'][0]
    assert item['material_ids']
    combo=service.read(['2-s3-q9'])['items'][0]
    assert combo['independent_sale']=='unknown'


def test_release_build_and_introduction_unchanged_in_order(reviewed):
    graph, cfg, ledger = reviewed
    result = compile_catalog_release(cfg, graph.model_dump(mode='json'), trial=True)
    assert result['schema_version'] == 2
    old = ledger['before']['introductions']
    assert [[i.id for i in p.items] for p in graph.introductions] == [[i['id'] for i in p['items']] for p in old]


def test_discovery_exposes_service_and_finds_calendar_beyond_first_imported_faq(reviewed):
    from beta.catalog_runtime import prompt
    graph, cfg, _ = reviewed
    release = compile_catalog_release(cfg, graph.model_dump(mode='json'), trial=True)
    context = json.loads(prompt(release, 'au_chinese').splitlines()[-1])['catalogue_context']
    assert context['knowledge_access']['count']>100
    assert context['knowledge_access']['dimensions']['business_calendar_reference']>=1
    assert 'service_knowledge_directory' not in context
    service = CatalogService(graph, mode='au_chinese')
    calendars=service.search('新州', ['knowledge'], [], {}, {}, limit=12)
    assert any(m['entity']['id']=='4-s5-holiday-2' for m in calendars['matches'])
    result = service.search('桃花9日', ['route'], [], {}, {}, limit=12)
    rows = {m['entity']['id']:m for m in result['matches']}
    assert '中文导游拼团' in rows['au-cn-p9']['planning_conditions']['service'][0]['value']
    assert '英文私人团' in rows['en-p9']['planning_conditions']['service'][0]['value']
    assert rows['au-cn-p9']['planning_conditions']['departure_reference']
    card = service.read(['3-s20-q25'])['items'][0]
    assert {f['key'] for f in card['facts']} == {'reviewed_reference', 'product_scope'}
    assert next(f for f in card['facts'] if f['key']=='product_scope')['value']['au_chinese']==['au-cn-p11','au-cn-p9']


def test_review_import_is_atomic_idempotent_and_visible_as_confirmation(reviewed, tmp_path, monkeypatch):
    from beta.db import factory, initialize, put, Record
    from beta.config import digest
    from scripts.package_reviewed_candidate_20261208 import bundle
    from scripts.install_reviewed_candidate_20261208 import install
    from sqlalchemy import select
    monkeypatch.setenv('DATABASE_URL','sqlite:///'+(tmp_path/'review.db').as_posix())
    monkeypatch.setenv('BETA_BLOB_ROOT',str(ROOT/'data/blobs'))
    engine,sessions=factory();initialize(engine)
    _,_,ledger=reviewed
    with sessions() as db:
        put(db,'user',{'role':'admin','password':'unchanged'},id='admin',owner='admin')
        put(db,'budget',{'approved':True,'limit_cny':10,'reserved_cny':5},id='model-budget')
        put(db,'catalog',ledger['before'],id='base',owner='admin')
        db.commit()
    payload=bundle('base');payload['configuration']['provider']='unconfigured'
    path=tmp_path/'bundle.json';path.write_text(json.dumps(payload,ensure_ascii=False),'utf8')
    result=install(path)
    assert install(path)==result
    with sessions() as db:
        assert db.get(Record,'model-budget').payload['reserved_cny']==5
        assert db.get(Record,'admin').payload['password']=='unchanged'
        assert db.get(Record,'base').kind=='catalog'
        graph=db.get(Record,result['catalog_id']).payload
        changes=list(db.scalars(select(Record).where(Record.kind=='catalog_change',Record.owner==result['catalog_id'])))
        for c in changes:
            item=next(i for i in graph[c.payload['collection']] if i['id']==c.payload['item_id'])
            assert c.payload['applied_digest']==digest(item)
        assert len(list(db.scalars(select(Record).where(Record.kind=='issue_decision',Record.owner==result['catalog_id']))))==15
    payload['review_ledger_sha256']='new-candidate'
    payload['base_catalog_digest']='changed'
    path.write_text(json.dumps(payload),'utf8')
    with pytest.raises(AssertionError,match='Review base changed'):install(path)
