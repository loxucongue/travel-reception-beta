from datetime import date
import json
import pytest
from beta.catalog import Catalog,FinancialTerm,customer_catalog
from beta.catalog_release import compile_catalog_release,default_configuration
from scripts.build_tibet_candidate import build
from test_catalog_v2 import entity,E
from test_boundaries import env,client


def term(**kwargs):
    return FinancialTerm(id='tip',product_id='route',kind='tip',description='Suggested guide tip',
        amount='30',currency='CNY',unit='person_day',conditions=['Not included; no total calculation'],
        evidence=[E],audience='customer',**kwargs)


def test_financial_projection_requires_review_scope_and_validity():
    e=entity();e.id='route'
    graph=Catalog(entities=[e],financial_terms=[term()])
    assert customer_catalog(graph,date(2026,11,29))[0]['financial_terms']==[]
    graph.financial_terms[0].status='approved'
    projected=customer_catalog(graph,date(2026,11,29))[0]['financial_terms']
    assert projected[0]['amount']=='30'
    assert 'quote' not in projected[0]['evidence'][0]
    graph.financial_terms[0].audience='internal'
    assert customer_catalog(graph,date(2026,11,29))[0]['financial_terms']==[]
    graph.financial_terms[0].audience='customer';graph.financial_terms[0].valid_until=date(2020,1,1)
    assert customer_catalog(graph,date(2026,11,29))[0]['financial_terms']==[]


def test_pending_term_prevents_formal_release_and_wrong_product_is_invalid():
    e=entity();e.id='route'
    graph=Catalog(entities=[e],financial_terms=[term()])
    with pytest.raises(ValueError,match='Unreviewed'):
        compile_catalog_release(default_configuration('c'),graph)
    with pytest.raises(ValueError,match='Missing financial'):
        Catalog(financial_terms=[term()])


def test_quote_total_does_not_add_compensation_or_unreviewed_charges():
    from test_catalog_v2 import service,price
    result=service(prices=[price()],financial_terms=[term()]).quote('route','2026-12-01',2,0,'shared')
    assert result['offers'][0]['total']=='200'
    assert result['offers'][0]['total_scope']=='fare_only'
    assert result['financial_terms']==[] and result['financial_terms_pending'] is True
    assert result['financial_terms_included_in_total'] is False


def test_migrated_fare_cannot_escape_via_approved_product_prose():
    graph,reviews=build()
    for e in graph.entities:
        e.status='approved'
        for f in e.facts:f.status='approved'
    winter=next(e for e in customer_catalog(graph,date(2026,11,29)) if e['id']=='tibet_winter_8d')
    assert '9280' not in json.dumps(winter,ensure_ascii=False)
    assert winter['financial_terms']==[] and winter['offer_ids']==[]
    assert any(p.amount==9280 for p in graph.prices)
    split_ids={(r['entity_id'],r['fact_id']) for r in reviews if r.get('classification')=='financial_separation'}
    assert {('tibet_essence_8d','tibet_essence_8d.group-0'),
            ('tibet_winter_8d','tibet_winter_8d.group-0')} <= split_ids
    assert not any(f['value'].find('加400')>=0 for f in winter['facts'] if isinstance(f['value'],str))
    assert all(t.status=='imported' for t in graph.financial_terms)
    assert any(t.kind=='compensation' for t in graph.financial_terms)
    assert any(t.kind=='refund' for t in graph.financial_terms)


def test_financial_review_is_separate_versioned_and_edits_revoke_approval(env):
    e=entity();e.id='route'
    c=client(env,'reviewer')
    doc=c.post('/api/domain/catalog',json={'data':Catalog(entities=[e],financial_terms=[term(status='approved')]).model_dump(mode='json')}).json()
    assert doc['data']['financial_terms'][0]['status']=='imported'
    path='/api/domain/catalog/'+doc['id']+'/financial_terms/tip/review'
    body={'revision':doc['revision'],'decision':'approved','note':'Confirmed source and product conditions'}
    assert client(env,'annotator').post(path,json=body).status_code==403
    response=c.post(path,json=body);assert response.status_code==200
    updated=response.json();assert updated['data']['financial_terms'][0]['status']=='approved'
    assert c.post(path,json=body).status_code==409
    updated['data']['financial_terms'][0]['conditions']=['Revised condition requiring review']
    saved=c.put('/api/domain/catalog/'+doc['id'],json={'revision':updated['revision'],'data':updated['data']}).json()
    assert saved['data']['financial_terms'][0]['status']=='imported'
