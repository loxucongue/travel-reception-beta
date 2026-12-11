from copy import deepcopy
from scripts.prepare_inherited_products_20261211 import prepare, PRODUCTS
from beta.catalog import Catalog, Entity


def test_dependency_review_cannot_activate_old_facts_or_prices():
    evidence=[{'source_id':'html','pointer':'section','source_kind':'business_document'}]
    graph=Catalog(entities=[Entity(id=id,kind='route',names={'zh':id},status='approved',
        source_version='new',evidence=evidence) for id in PRODUCTS]).model_dump(mode='json')
    source={'skills':{'routes':{old:{'facts':[{'id':'x','text':'unverified old statement'}],
        'groups':{'intro':{'text':'old intro','assets':['old-key']}},
        'introduction_sequence':['intro'],'scripts':[],'party_pricing':{'base_price_cny':100}}
        for old in PRODUCTS.values()}}}
    before=deepcopy(graph);draft,review=prepare(graph,source,'a'*64,1)
    assert graph==before
    assert draft['prices']==[] and draft['introductions']==[]
    assert all(e['status']=='imported' for e in draft['entities'])
    assert all(f['status']=='imported' and f['audience']=='internal' for e in draft['entities'] for f in e['facts'])
    assert all(r['ordered_introduction'][0]['asset_keys']==['old-key'] for r in review)
