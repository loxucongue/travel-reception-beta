import hashlib
import pytest
from scripts.tibet_acceptance import ROOT,rehearsal_catalog
from beta.catalog_release import compile_catalog_release,default_configuration


def test_full_rehearsal_is_source_checked_without_approving_originals():
    source=ROOT/'seed/tibet-v2/catalog.json'
    before=source.read_bytes()
    graph,report=rehearsal_catalog()
    assert source.read_bytes()==before
    assert report['source_sha256']==hashlib.sha256(before).hexdigest()
    assert report['business_approved'] is False
    assert len(report['pending_visual_entities'])==10
    assert all(e.status=='imported' for e in graph.entities if e.id in report['pending_visual_entities'])
    assert sum(e.kind=='route' for e in graph.entities)==7
    assert all(p.status!='approved' for p in graph.prices)
    assert all(m.status!='approved' for m in graph.materials)
    winter=next(e for e in graph.entities if e.id=='tibet_winter_8d')
    conflict=next(f for f in winter.facts if f.id=='tibet_winter_8d.followup_20261019_tea-0')
    assert conflict.status=='conflict'
    for product in ('tibet_essence_8d','tibet_linzhi_8d','tibet_overview_10d'):
        fact=next(f for e in graph.entities if e.id==product for f in e.facts if f.id==product+'.booking-1')
        assert fact.status=='conflict'
    pending=set(map(tuple,report['pending_embedded_price_facts']))
    assert not pending
    assert graph.financial_terms and all(t.status=='imported' for t in graph.financial_terms)
    for product in ('tibet_essence_8d','tibet_winter_8d'):
        entity=next(e for e in graph.entities if e.id==product)
        assert not any(f.id==product+'.group-0' for f in entity.facts)
        assert entity.offer_ids
    for product in ('tibet_essence_8d','tibet_overview_10d'):
        fact=next(f for e in graph.entities if e.id==product for f in e.facts if f.id==product+'.followup_20261019_tea-0')
        assert fact.status=='conflict'
    assert all(f.status!='approved' for e in graph.entities for f in e.facts if (e.id,f.id) in pending)
    cfg=default_configuration('test')
    snapshot=compile_catalog_release(cfg,graph,trial=True)
    assert snapshot['trial_only'] is True
    with pytest.raises(ValueError,match='Unreviewed'):
        compile_catalog_release(cfg,graph)
