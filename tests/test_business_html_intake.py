"""Source-specific import acceptance, not phrase checks on model answers."""
import hashlib,json
from pathlib import Path
from datetime import date
import pytest
from beta.catalog import Catalog,customer_catalog
from beta.catalog_release import compile_catalog_release

ROOT=Path(__file__).resolve().parents[1]
@pytest.fixture(scope='module')
def source():
    p=ROOT/'private/business-html-20261206'
    if not (p/'catalog.json').exists():pytest.skip('Private business source fixture not installed')
    return p,json.loads((p/'catalog.json').read_text(encoding='utf8'))

def test_source_coverage(source):
    p,g=source;x=json.loads((p/'extracted.json').read_text(encoding='utf8'))
    coverage=json.loads((p/'coverage.json').read_text(encoding='utf8'))
    assert len(x['sources'])==4 and len(x['sections'])==48
    assert {s['id'] for s in x['sections']}=={c['id'] for c in coverage}
    assert all(c['source_retained'] for c in coverage)
    assert all(i['status']=='extracted' for i in x['images'])

def test_asset_bytes_and_provenance(source):
    _,g=source
    for m in g['materials']:
        p=(ROOT/m['blob_path']).resolve()
        assert p.is_relative_to((ROOT/'data/blobs').resolve())
        assert p.name==m['sha256']  # Actual authenticated asset endpoint contract.
        assert hashlib.sha256(p.read_bytes()).hexdigest()==m['sha256']
        assert m['evidence']

def test_product_families_are_not_merged(source):
    _,g=source;es={e['id']:e for e in g['entities']}
    assert len([e for e in es.values() if e['kind']=='route'])==20
    assert es['en-b8']['module_ids']!=es['au-cn-b8']['module_ids']
    assert '纳木措' in ' '.join(str(es[i]['facts']) for i in es['en-b8']['module_ids'])
    assert '纳木措' not in ' '.join(str(es[i]['facts']) for i in es['au-cn-b8']['module_ids'])
    assert not es['en-b8']['offer_ids'] and not es['au-cn-b8']['offer_ids']
    assert es['en-b8']['material_ids'] and es['en-e10']['material_ids']
    assert es['en-b8']['experience_ids']
    assert '药王山' in es['en-p11-d5']['summary']
    assert '鲁朗小镇' not in es['en-p11-d3']['summary']
    assert '24小时' not in es['en-p11-d11']['summary']
    assert es['au-cn-b8-d5']['overnight']['state']=='known'
    assert '完整8日参考安排' in next(f['value'] for f in es['en-b8']['facts'] if f['key']=='itinerary_precision')

def test_customer_projection_has_no_internal_price_or_scripts(source):
    _,g=source;view=customer_catalog(Catalog.model_validate(g),date(2026,12,6),'sales')
    serialized=json.dumps(view,ensure_ascii=False)
    assert '6080' not in serialized and '每多2位再 -200' not in serialized
    assert '每一則都用問句結尾' not in serialized
    assert all('blob_path' not in str(v) for v in view)
    assert all(p['kind']=='reference' and p['reference_terms']['unconfirmed'] for p in g['prices'])

def test_introduction_preserves_both_text_and_images(source):
    p,g=source;intro=g['introductions'][0]
    assert len([i for i in intro['items'] if i['kind']=='fact'])==13
    assert len([i for i in intro['items'] if i['kind']=='material'])==17
    assert intro['items'][0]['kind']=='fact' and intro['items'][1]['kind']=='material'
    assert len({i['id'] for i in intro['items']})==30
    images=json.loads((p/'extracted.json').read_text(encoding='utf8'))['images']
    materials={m['id']:m for m in g['materials']}
    for item in intro['items']:
        if item['kind']=='material':
            sha=materials[item['reference_id']]['sha256']
            assert any(i['sha256']==sha and i['source_id']=='zip-jiangnan' for i in images)

def test_review_scope_is_trial_only(source):
    p,g=source;cfg=json.loads((p/'configuration.json').read_text(encoding='utf8'));cfg['provider']='unconfigured'
    assert compile_catalog_release(cfg,g,trial=True)['trial_only']
    with pytest.raises(ValueError,match='Unreviewed catalogue'):
        compile_catalog_release(cfg,g)

def test_planning_examples_are_not_misrepresented_as_base_route_days(source):
    _,g=source;es={e['id']:e for e in g['entities']}
    assert not es['beijing-5d']['module_ids'] and not es['jiangnan-5d']['module_ids']
    assert len(es['2-s3-q9']['module_ids'])==3
    assert len(es['2-s3-q11']['module_ids'])==5
    assert '環球影城' in es[es['2-s3-q11']['module_ids'][-1]]['summary']
    assert es['2-s3-q9']['independent_sale']=='not_allowed'
    assert len(es['2-s3-q9']['material_ids'])>=2
    assert len(es['1-s10-q10']['module_ids'])==3

def test_winter_discovery_returns_actual_seasonal_products(source):
    from beta.catalog_service import CatalogService
    _,g=source;s=CatalogService(g,mode='au_chinese')
    for query in ['冬游 西藏 冬季 西藏旅游','winter Tibet glaciers','冬遊']:
        matches=s.search(query,['route'],['tibet'],{},{},limit=2)['matches']
        assert {m['entity']['id'] for m in matches}=={'en-w8','au-cn-w8'}
