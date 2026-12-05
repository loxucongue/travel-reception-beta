import json

from beta.catalog_service import CatalogService
from scripts.tibet_diagnostic import diagnostic_catalog
from beta.catalog_actions import read_call


def test_default_agent_overview_is_explicit_and_can_reload_all_evidence():
    graph=diagnostic_catalog();snapshot={'catalog':graph.model_dump(mode='json'),'config':{'tools':['read_catalog']}}
    product='peach_11d_2027'
    overview=read_call(snapshot,'read_catalog',{'ids':[product]})['items'][0]
    full=read_call(snapshot,'read_catalog',{'ids':[product],'detail_level':'complete'})['items'][0]
    assert overview['view']=='overview' and overview['facts']==[]
    assert overview['available_dimensions']==full['available_dimensions']
    assert overview['available_introductions']==full['available_introductions']
    assert overview['applicable_rules']==full['applicable_rules']
    assert 'itinerary' not in overview and 'financial_terms' not in overview
    assert len(json.dumps(overview))<len(json.dumps(full))*.5
    reload={k:v for k,v in overview['reload_omitted'].items() if k!='tool'}
    assert read_call(snapshot,'read_catalog',reload)['items'][0]==full
    dimension=full['facts'][0]['key']
    focused=read_call(snapshot,'read_catalog',{'ids':[product],'dimensions':[dimension]})['items'][0]
    assert focused['view']=='focused'
    assert focused['facts']==[f for f in full['facts'] if f['key']==dimension]


def test_agent_overview_does_not_create_hidden_or_missing_products():
    from test_catalog_v2 import entity, E
    from beta.catalog import Catalog, CatalogFact
    from datetime import date
    approved=entity(facts=[CatalogFact(id='public',key='hotel',value='Documented hotel',
        evidence=[E],audience='customer',status='approved'),
        CatalogFact(id='private',key='supplier_margin',value='private margin',evidence=[E],status='approved')])
    pending=entity(id='pending');pending.status='imported'
    snapshot={'catalog':Catalog(entities=[approved,pending]).model_dump(mode='json'),'config':{'tools':['read_catalog']}}
    result=read_call(snapshot,'read_catalog',{'ids':['route','pending','missing']},today=date(2026,12,6))
    assert result['status']=='insufficient_data' and result['unavailable_ids']==['pending','missing']
    assert len(result['items'])==1 and 'hotel' in result['items'][0]['available_dimensions']
    assert 'supplier_margin' not in json.dumps(result) and 'private adjacent text' not in json.dumps(result)
    fetched=read_call(snapshot,'read_catalog',{'ids':['route'],'dimensions':['hotel']})
    assert fetched['items'][0]['facts'][0]['value']=='Documented hotel'


def test_model_selected_dimension_retains_all_matching_facts_and_sources():
    service=CatalogService(diagnostic_catalog())
    product='peach_11d_2027'
    full=service.read([product])['items'][0]
    dimension=full['facts'][0]['key']
    focused=service.read([product],[dimension])['items'][0]
    assert focused['facts']==[f for f in full['facts'] if f['key']==dimension]
    assert 'itinerary' not in focused
    assert focused['applicable_rules']==full['applicable_rules']
    assert focused['evidence']==full['evidence']
    assert 'Partial' in focused['coverage']
    assert len(json.dumps(focused))<len(json.dumps(full))
    # A focused read does not mutate the catalogue or hide later full reads.
    assert service.read([product])['items'][0]==full


def test_itinerary_and_unknown_dimensions_are_explicit():
    service=CatalogService(diagnostic_catalog());product='peach_11d_2027'
    result=service.read([product],['itinerary','unknown_topic'])['items'][0]
    assert len(result['itinerary']['days'])==11
    assert result['unknown_dimensions']==['unknown_topic']
    assert result['facts']==[]
    missing=service.read(['nonexistent'],['itinerary'])
    assert missing['status']=='insufficient_data' and missing['items']==[]


def test_focused_questions_skip_unrequested_media_and_financial_details_with_reload():
    service=CatalogService(diagnostic_catalog());product='peach_11d_2027'
    full=service.read([product])['items'][0]
    focused=service.read([product],['itinerary'])['items'][0]
    assert 'material_references' not in focused and 'financial_terms' not in focused
    assert focused['omitted_dimensions']==['materials','financial_terms']
    restored=service.read([product],focused['reload_omitted']['dimensions'])['items'][0]
    assert restored['material_references']==full['material_references']
    assert restored['financial_terms']==full['financial_terms']
    card=service.present([product],{},'itinerary',['itinerary'])['cards'][0]
    assert card['material_references']==[]
    assert card['details']['itinerary']==focused['itinerary']
    chosen=[r['id'] for r in full['material_references'][:2]]
    selected=service.present([product],{},'itinerary',['itinerary'],material_ids=chosen)['cards'][0]
    assert selected['material_references']==full['material_references'][:2]
    assert selected['material_ids']==chosen
    rejected=service.present([product],{},'comparison',['hotel'],material_ids=['unavailable'])
    assert rejected['status']=='insufficient_data' and rejected['cards']==[]
