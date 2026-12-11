from copy import deepcopy
import pytest
from beta.catalog_service import CatalogService
from scripts.advisor_tip_terms_20261211 import (
    PRIVATE_PRODUCTS, FAQ_ID, SOURCE_QUOTE, TIP_QUOTE, structure_tip_terms,
)


def fixture():
    ev=[{'source_id':'英文澳洲2.0.html','sha256':'a'*64,'source_kind':'business_document'}]
    base={'evidence':ev,'status':'approved','source_version':'1','supplier_id':'china2go'}
    entities=[{**base,'id':'tibet','kind':'destination','names':{'en':'Tibet'}}]
    entities += [{**base,'id':id,'kind':'route','names':{'en':id},'destination_ids':['tibet']}
                 for id in PRIVATE_PRODUCTS | {'chinese-shared'}]
    entities.append({**base,'id':FAQ_ID,'kind':'knowledge','names':{'en':'Tips'},
        'destination_ids':['tibet'],'facts':[
            {'id':'raw','key':'source_answer','value':TIP_QUOTE,'evidence':ev,'audience':'internal','status':'approved'},
            {'id':'reviewed','key':'reviewed_reference','value':TIP_QUOTE,'evidence':ev,'audience':'customer','status':'approved'}]})
    return {'entities':entities,'financial_terms':[],'prices':[]}, [
        {'id':'3-s1','text':SOURCE_QUOTE},{'id':'3-s15','text':TIP_QUOTE}]


def test_relocates_fee_terms_to_documented_products_without_changing_shared_policy():
    graph,sections=fixture();before=deepcopy(graph)
    new,review=structure_tip_terms(graph,sections)
    assert graph==before and new['prices']==before['prices']
    assert len(review['added_terms'])==24
    source=next(e for e in new['entities'] if e['id']==FAQ_ID)
    assert source['facts'][0]['value']==TIP_QUOTE and source['facts'][0]['audience']=='internal'
    for mode in ('sales','platform'):
        service=CatalogService(new,mode=mode)
        for id in PRIVATE_PRODUCTS:
            terms=service.read([id],dimensions=['financial_terms'])['items'][0]['financial_terms']
            assert len(terms)==2
            assert all(t['amount']=='30' and t['unit']=='person_day' and t['currency']=='CNY' for t in terms)
        assert service.read(['chinese-shared'],dimensions=['financial_terms'])['items'][0]['financial_terms']==[]
        facts=service.read([FAQ_ID])['items'][0]['facts']
        assert len(facts)==1 and facts[0]['value']['documented_product_ids']==sorted(PRIVATE_PRODUCTS)


@pytest.mark.parametrize('change',['source','existing','missing_product'])
def test_scope_changes_and_existing_terms_require_review(change):
    graph,sections=fixture()
    if change=='source':sections[1]['text']='changed'
    if change=='existing':graph['financial_terms']=[{'id':'en-t5-tip-guide'}]
    if change=='missing_product':graph['entities']=[e for e in graph['entities'] if e['id']!='en-t5']
    with pytest.raises(ValueError):structure_tip_terms(graph,sections)
