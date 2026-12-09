from copy import deepcopy
from datetime import date
import pytest
from beta.catalog import Catalog, CatalogFact, Entity, SharedFactReference
from beta.catalog_service import CatalogService

E=[{'source_id':'terms','source_kind':'business_document'}]

def graph():
    source=Entity(id='terms',kind='knowledge',names={'en':'Shared terms'},evidence=E,status='approved',source_version='1',
        facts=[CatalogFact(id='food',key='food',value='Breakfast included; other meals separate',audience='customer',status='approved',evidence=E)])
    route=Entity(id='route',kind='route',names={'en':'Route'},evidence=E,status='approved',source_version='1',
        shared_fact_refs=[SharedFactReference(entity_id='terms',fact_ids=['food'],evidence=E,status='approved')])
    other=route.model_copy(deep=True,update={'id':'other','shared_fact_refs':[]})
    return Catalog(entities=[source,route,other]).model_dump(mode='json')

def test_shared_fact_is_retrievable_searchable_and_keeps_source():
    g=graph();before=deepcopy(g);s=CatalogService(g)
    r=s.read(['route'],['food'])['items'][0]
    assert r['facts'][0]['value']=='Breakfast included; other meals separate'
    assert r['shared_fact_origins'][0]['source_entity_id']=='terms'
    assert r['facts'][0]['evidence'][0]['source_id']=='terms'
    assert 'food' in s.read(['route'],detail_level='overview')['items'][0]['available_dimensions']
    assert s.read(['other'],['food'])['items'][0]['unknown_dimensions']==['food']
    assert s.search('breakfast',['route'],[],{}, {})['matches'][0]['entity']['id']=='route'
    assert g==before

@pytest.mark.parametrize('change',[{'audience':'internal'},{'status':'retired'},{'valid_until':'2026-01-01'},
                                   {'valid_from':'2028-01-01'},{'scope':{'service_modes':['elsewhere']}}])
def test_link_cannot_bypass_visibility_or_dates(change):
    g=graph();g['entities'][0]['facts'][0].update(change)
    r=CatalogService(g,today=date(2027,1,1),mode='sales').read(['route'],['food'])['items'][0]
    assert not r['facts'] and 'shared_fact_origins' not in r
    assert 'shared_fact_refs' not in r

def test_link_cannot_bypass_source_read_permission():
    g=graph();g['rules']=[{'id':'deny','kind':'permission','key':'tool:read_catalog','value':False,
        'scope':{'product_ids':['terms']},'evidence':E,'status':'approved'}]
    assert not CatalogService(g).read(['route'],['food'])['items'][0]['facts']

def test_product_exception_is_not_overwritten_or_silently_selected():
    g=graph();g['entities'][1]['facts']=[CatalogFact(id='local-food',key='food',value='No meals',audience='customer',status='approved',evidence=E).model_dump(mode='json')]
    r=CatalogService(g).read(['route'],['food'])['items'][0]
    assert {f['value'] for f in r['facts']}=={'No meals','Breakfast included; other meals separate'}
    assert 'no silent override' in r['shared_fact_resolution']

def test_broken_reference_is_rejected_not_guessed():
    g=graph();g['entities'][1]['shared_fact_refs'][0]['fact_ids']=['missing']
    with pytest.raises(ValueError):Catalog.model_validate(g)

def test_unapproved_link_and_retired_source_are_not_active():
    for target in ('link','source'):
        g=graph()
        if target=='link':g['entities'][1]['shared_fact_refs'][0]['status']='imported'
        else:g['entities'][0]['status']='retired'
        assert not CatalogService(g).read(['route'],['food'])['items'][0]['facts']
