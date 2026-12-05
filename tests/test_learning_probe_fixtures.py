from scripts.probe_tibet_learning import fixture
from beta.catalog import Catalog, Entity, CatalogFact
from beta.domain import Evidence


def test_controlled_fault_does_not_modify_source_or_other_probe():
    evidence=Evidence(source_id='original',source_kind='business_document',quote='含酒店早餐')
    graph=Catalog(entities=[Entity(id='peach_11d_2027',kind='route',names={'zh':'桃花11日'},
        source_version='test',evidence=[evidence],status='approved',facts=[CatalogFact(
            id='peach_11d_2027.fare-included-reviewed',key='included',value='含酒店早餐',
            evidence=[evidence],audience='customer',status='approved')])])
    before=graph.model_dump(mode='json')
    faulty,*_=fixture('fact',graph)
    method,*_=fixture('communication',graph)
    assert graph.model_dump(mode='json')==before
    fact=faulty['entities'][0]['facts'][0]
    assert fact['value']!='含酒店早餐'
    assert fact['value']=='酒店早餐不包含。'
    assert fact['evidence'][0]['source_id']=='controlled-defect-breakfast'
    assert method['entities'][0]['facts'][0]['value']=='含酒店早餐'
    assert fixture('fact',graph)[4]==['peach_11d_2027']
    assert fixture('context',graph)[4]==[]
