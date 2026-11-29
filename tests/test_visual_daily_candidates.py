import copy
import json
import pytest
from scripts.build_tibet_candidate import build, ROOT
from scripts.visual_daily_candidates import apply_visual_daily_candidates
from beta.catalog import customer_catalog
from datetime import date


def test_visual_days_keep_source_and_unknowns_without_auto_approval():
    graph,reviews=build()
    route=next(e for e in graph.entities if e.id=='tibet_overview_10d')
    modules={e.id:e for e in graph.entities}
    assert len(route.module_ids)==10
    seventh=modules[route.module_ids[6]]
    assert seventh.overnight.value=='珠峰供氧絨布旅館'
    assert seventh.overnight.evidence[0].pointer=='image:DAY07/overnight'
    assert all(modules[mid].transport.state=='unknown' for mid in route.module_ids)
    assert modules[route.module_ids[-1]].overnight.state=='unknown'
    assert all(modules[mid].status=='imported' for mid in route.module_ids)
    assert not customer_catalog(graph,date(2026,11,29))
    assert any(r.get('classification')=='visual_daily_candidate' and r['notes'] for r in reviews)


@pytest.mark.parametrize('mutation',['hash','scope','sequence','existing'])
def test_visual_import_refuses_stale_or_conflicting_evidence(mutation):
    graph,_=build()
    route=next(e for e in graph.entities if e.id=='tibet_overview_10d')
    if mutation!='existing':route.module_ids=[]
    document=json.loads((ROOT/'seed/tibet-v2/visual-daily-extractions.json').read_text(encoding='utf8'))
    materials=json.loads((ROOT/'seed/materials.json').read_text(encoding='utf8'))
    material=next(m for m in materials if m['id']==document['routes'][0]['material_id'])
    if mutation=='hash':material['sha256']='0'*64
    if mutation=='scope':material['route_ids']=[]
    if mutation=='sequence':document['routes'][0]['days'].pop()
    before=copy.deepcopy(graph.model_dump())
    with pytest.raises(ValueError):apply_visual_daily_candidates(graph,document,materials)
    assert graph.model_dump()==before
