import json

from beta.catalog_service import CatalogService
from scripts.tibet_diagnostic import diagnostic_catalog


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
