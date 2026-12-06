from copy import deepcopy
import json
from pathlib import Path
import pytest
from beta.catalog import Catalog
from beta.config import digest
from scripts.discovery_summary_review import apply_discovery_summaries


def fixture():
    evidence=[{'source_id':'source','source_kind':'business_document'}]
    graph=Catalog.model_validate({'entities':[{'id':'r','kind':'route','names':{'en':'Route'},
        'status':'approved','source_version':'1','evidence':evidence,'facts':[
        {'id':'r.hotel','key':'hotel','value':'Hotels except a shared room on day 7.',
         'status':'approved','audience':'customer','evidence':evidence}]}]})
    fact=graph.entities[0].facts[0]
    review={'trial_only':True,'business_approved':False,'items':[{'product_id':'r',
        'expected_summary':'','facts':[{'id':fact.id,'sha256':digest(fact.model_dump(mode='json'))}]}]}
    return graph,review


def test_summary_reuses_whole_fact_and_keeps_original_evidence():
    graph,review=fixture();original=deepcopy(graph.entities[0].facts)
    decisions=apply_discovery_summaries(graph,review)
    assert graph.entities[0].summary==original[0].value
    assert graph.entities[0].facts==original
    assert decisions[0]['evidence'][0]['source_id']=='source'
    assert decisions[0]['business_approved'] is False


@pytest.mark.parametrize('change',[{'audience':'internal'},{'status':'retired'},
    {'valid_until':'2026-01-01'},{'scope':{'service_modes':['sales']}},
    {'scope':{'product_ids':['other']}}])
def test_summary_cannot_make_conditional_private_or_retired_fact_global(change):
    graph,review=fixture();raw=graph.model_dump(mode='json');raw['entities'][0]['facts'][0].update(change)
    graph=Catalog.model_validate(raw)
    review['items'][0]['facts'][0]['sha256']=digest(graph.entities[0].facts[0].model_dump(mode='json'))
    with pytest.raises(ValueError,match='public, approved'):apply_discovery_summaries(graph,review)
    assert graph.entities[0].summary==''


def test_changed_facts_and_operator_summary_require_new_review():
    graph,review=fixture();graph.entities[0].facts[0].value='Changed condition'
    with pytest.raises(ValueError,match='source changed'):apply_discovery_summaries(graph,review)
    graph,review=fixture();graph.entities[0].summary='Operator update'
    with pytest.raises(ValueError,match='summary changed'):apply_discovery_summaries(graph,review)


def test_current_nine_products_have_exact_sourced_summaries():
    from scripts.lifecycle_catalog import lifecycle_catalog
    from beta.catalog_service import CatalogService
    graph,_=lifecycle_catalog()
    review=json.loads(Path('docs/flash-hardening-20261206/discovery-summary-review.json').read_text(encoding='utf8'))
    decisions=apply_discovery_summaries(graph,review)
    routes={e.id for e in graph.entities if e.kind=='route'}
    assert {d['product_id'] for d in decisions}==routes and len(routes)==9
    service=CatalogService(graph.model_dump(mode='json'))
    for d in decisions:
        assert service.read([d['product_id']],detail_level='overview')['items'][0]['summary']==d['summary']
        assert d['evidence'] and len(d['summary'])<500
