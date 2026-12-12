import hashlib
import json
from copy import deepcopy
from datetime import date
import pytest
from beta.catalog import Catalog, customer_catalog
from scripts.restore_clean_dependencies_20261212 import ROOT, BASE, SOURCE, EXPECTED_SHA, PRODUCTS, restore


@pytest.fixture(scope='module')
def restored():
    if not BASE.exists() or not (ROOT/SOURCE).exists():
        pytest.skip('Protected production capture required for migration acceptance')
    raw=(ROOT/SOURCE).read_bytes()
    snapshot=json.loads(next(r for r in json.loads(raw)['runs'] if r['id']==15900)['input_snapshot'])
    base=json.loads(BASE.read_text('utf8')); before=deepcopy(base)
    result,review=restore(base,snapshot,hashlib.sha256(raw).hexdigest(),ROOT/'data/blobs')
    assert base==before
    return base,result,review,snapshot


def test_all_112_sources_have_disposition_and_raw_prices_not_restored(restored):
    base,result,review,_=restored
    assert len(review)==112
    for key in ('prices','financial_terms','materials','rules'):
        assert result[key]==Catalog.model_validate(base).model_dump(mode='json')[key]
    assert {e['id'] for e in result['entities']}=={e['id'] for e in base['entities']}


def test_new_facts_and_evidence_do_not_reintroduce_rejected_promises(restored):
    _,result,_,_=restored
    facts=[f for e in result['entities'] for f in e['facts'] if '-clean-' in f['id']]
    serial=json.dumps(facts,ensure_ascii=False)
    for unwanted in ('85-90%', '30天', '12180', '免費贈送的體驗', '結算價', '健康報告'):
        assert unwanted not in serial
    for f in facts:
        assert len(f['scope']['product_ids'])==1
        assert f['qualifier_fact_ids']==[f['scope']['product_ids'][0]+'-market-scope']
        assert all(p['sha256']==EXPECTED_SHA for p in f['evidence'])


@pytest.mark.parametrize('product',PRODUCTS)
def test_introduction_has_only_current_verified_map_and_readable_facts(restored,product):
    _,result,_,_=restored
    public=customer_catalog(Catalog.model_validate(result),date(2026,12,12),'sales')
    package=next(p for p in result['introductions'] if p['product_id']==product)
    assert len(package['items'])==7
    entity=next(e for e in public if e['id']==product)
    fact_ids={f['id'] for f in entity['facts']}
    assert all(i['reference_id'] in fact_ids for i in package['items'] if i['kind']=='fact')
    facts={f['id']:f for f in entity['facts']}
    assert all(isinstance(facts[i['reference_id']]['value'],str)
               for i in package['items'] if i['kind']=='fact')
    assert package['items'][0]['kind']=='material'


def test_wrong_source_and_missing_assets_fail_closed(restored,tmp_path):
    base,_,_,snapshot=restored
    with pytest.raises(ValueError,match='not been reviewed'):
        restore(base,snapshot,'wrong',tmp_path)
    with pytest.raises(ValueError,match='Poster bytes'):
        restore(base,snapshot,EXPECTED_SHA,tmp_path)


def test_unrelated_english_products_unchanged(restored):
    base,result,_,_=restored
    normalized=Catalog.model_validate(base).model_dump(mode='json')
    original={e['id']:e for e in normalized['entities']}
    assert all(e==original[e['id']] for e in result['entities'] if e['id'] not in PRODUCTS)
