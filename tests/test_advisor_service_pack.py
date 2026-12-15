from copy import deepcopy
import pytest
from scripts import advisor_service_pack_20261215 as pack


def sample():
    def fact(key):
        return dict(id=key,key=key,audience='customer',status='approved',evidence=[dict(pointer=key)])

    routes = [dict(id=rid,status='approved',module_ids=['a','b','c'],facts=[fact(k) for k in keys])
              for rid, keys in [('test',['travel_pace','shopping']),('jiangnan-5d',['included']),
                                ('beijing-5d',['included_reference'])]]
    nights = [dict(id=k,status='approved',
                   overnight=dict(value='拉萨',state='known',evidence=[dict(pointer=k)])) for k in 'abc']
    return dict(entities=routes+nights,introductions=[
        dict(product_id=r['id'],status='approved',items=[],evidence=[]) for r in routes])


@pytest.fixture
def graph(monkeypatch):
    monkeypatch.setattr(pack,'STAYS',{'test':1})
    monkeypatch.setattr(pack,'PRIVATE',())
    monkeypatch.setattr(pack,'SEASONAL',())
    return sample()


def test_coaching_copy_uses_product_evidence_without_overwriting_base(graph):
    original=deepcopy(graph)
    updated=pack.enrich(graph)
    assert graph==original
    stay,service=updated['entities'][0]['facts'][-2:]
    assert [ev['pointer'] for ev in stay['evidence'][:-1]]==list('abc')
    assert {ev['pointer'] for ev in service['evidence'][:-1]}=={'shopping','travel_pace'}
    assert [it['reference_id'] for it in updated['introductions'][0]['items']]==[stay['id'],service['id']]
    assert stay['value']['by_mode']['au_chinese']['zh']!=stay['value']['zh']
    with pytest.raises(ValueError):
        pack.enrich(updated)


@pytest.mark.parametrize('bad',[dict(value='另一城市'),dict(state='unknown'),dict(evidence=[])])
def test_editorial_stay_requires_each_overnight_source(graph,bad):
    graph['entities'][-2]['overnight'].update(bad)
    with pytest.raises(ValueError):
        pack.enrich(graph)


@pytest.mark.parametrize('bad',[dict(audience='internal'),dict(status='pending')])
def test_editorial_service_needs_a_public_approved_fact(graph,bad):
    graph['entities'][0]['facts'][0].update(bad)
    with pytest.raises(ValueError):
        pack.enrich(graph)
