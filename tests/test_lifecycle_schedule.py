import hashlib
import json

import pytest

from beta.catalog import Catalog,Entity
from beta.catalog_service import CatalogService
from scripts.lifecycle_schedule import add_operating_conditions


def setup(root):
    entities=[]
    for name,ranges in [('a',[['03-11','04-30']]),('b',[])]:
        folder=root/name;folder.mkdir()
        blob=json.dumps({'seasonal_pricing':{'years':[2027],'unavailable_ranges':ranges,
                    'private_departure_min_party_size':4,'group_pricing':{'internal_note':'do not expose'},
                    'weekday':1,'holiday_ranges':[['02-01','02-16']],'advisor_months':[12,1,2]}}).encode()
        (folder/'route-package.json').write_bytes(blob)
        entities.append(Entity(id=name,kind='route',names={'en':name},status='approved',source_version='1',
            evidence=[{'source_id':name+'/route-package.json','source_kind':'legacy_release','sha256':hashlib.sha256(blob).hexdigest()}]))
    return Catalog(entities=entities)


def test_schedule_scope_is_preserved_without_enabling_unreviewed_prices(tmp_path):
    graph=setup(tmp_path);decisions=add_operating_conditions(graph,tmp_path)
    service=CatalogService(graph)
    a=service.read(['a'])['items'][0]['facts'][0]
    b=service.read(['b'])['items'][0]['facts'][0]
    assert a['value']['documented_conditions']['unavailable_ranges']==[['03-11','04-30']]
    assert b['value']['documented_conditions']['unavailable_ranges']==[]
    assert a['value']['calendar_interpretation']['scheduled_weekdays']==['Tuesday']
    assert a['value']['calendar_interpretation']['confirmed_departures'] is False
    assert 'internal_note' not in json.dumps([a,b])
    assert a['scope']['product_ids']==['a'] and b['scope']['product_ids']==['b']
    result=service.quote('a',None,4,0,'private')
    assert result['offers']==[]
    assert result['operating_conditions']==[a]
    assert all(not d['price_arithmetic_enabled'] for d in decisions)


def test_changed_source_is_not_used(tmp_path):
    graph=setup(tmp_path)
    (tmp_path/'a/route-package.json').write_text('{}')
    with pytest.raises(ValueError,match='hash mismatch'):add_operating_conditions(graph,tmp_path)


def test_focused_read_and_comparison_keep_each_products_operating_conditions(tmp_path):
    graph=setup(tmp_path);add_operating_conditions(graph,tmp_path)
    service=CatalogService(graph)
    focused=service.read(['a'],['departure'])['items'][0]
    assert focused['facts']==[]
    assert focused['unknown_dimensions']==['departure']
    assert focused['operating_conditions'][0]['scope']['product_ids']==['a']
    compared=service.compare(['a','b'],['duration_days'])['options']
    assert compared[0]['operating_conditions'][0]['value']['documented_conditions']['unavailable_ranges']==[['03-11','04-30']]
    assert compared[1]['operating_conditions'][0]['value']['documented_conditions']['unavailable_ranges']==[]
    assert service.catalog==graph
