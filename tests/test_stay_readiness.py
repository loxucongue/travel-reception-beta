from copy import deepcopy
from hashlib import sha256

import pytest

from beta.readiness import inspect_catalog, Probe
from scripts import advisor_overnights_20261213 as correction
from test_followup_scope import entity
from test_scoped_rules import rule, snapshot


def inspect(release, tmp_path):
    probe = Probe(mode='platform',language='zh',as_of='2026-12-13')
    return inspect_catalog(release,probe,tmp_path)['rows'][0]['stays']


def stay(value):
    return dict(state='known',value=value,evidence=[dict(source_id='fixture',source_kind='business_document')])


def test_partial_overnights_are_evidence_not_proof_of_hotel_continuity(tmp_path):
    units=[entity('d1','module',overnight=stay('Location A')),entity('d2','module'),
           entity('d3','module',overnight=stay('Location A')),entity('d4','module')]
    route=entity('r',duration_days=stay(4),module_ids=[u.id for u in units])
    release=snapshot([], [route,*units])
    row=inspect(release,tmp_path)
    assert row==dict(state='partial',missing=1,nights=[
        dict(night=1,location='Location A'),dict(night=2,location=None),dict(night=3,location='Location A')])
    release['config']['tools'].remove('read_catalog')
    assert inspect(release,tmp_path) is None


def test_module_denial_removes_its_reference_from_ops_preview(tmp_path):
    route=entity('r',duration_days=stay(2),module_ids=['d1','d2'])
    units=[entity('d1','module',overnight=stay('Location B')),entity('d2','module')]
    assert inspect(snapshot([], [route,*units]),tmp_path)['state']=='documented'
    deny=rule(key='tool:read_catalog',kind='permission',value=False,audience='internal',scope={'product_ids':['d1']})
    view=inspect(snapshot([deny],[route,*units]),tmp_path)
    assert view['nights']==[dict(night=1,location=None)]


def test_incomplete_days_do_not_imply_no_moves(tmp_path):
    for n,state in ((1,'day_trip'),(3,'unverified')):
        assert inspect(snapshot([],[entity('r',duration_days=stay(n))]),tmp_path)==dict(state=state)


def test_reviewed_day_patch_is_atomic_and_rejects_new_source_or_shared_module(monkeypatch):
    html=b'<p>Sample night at B</p>'
    h=sha256(html).hexdigest()
    monkeypatch.setattr(correction,'SHA',h)
    monkeypatch.setattr(correction,'NIGHTS',[('r',1,'g','Sample night at B')])
    evidence=dict(source_id=correction.SOURCE_NAME,source_kind='business_document',pointer='g',sha256=h)
    original=dict(entities=[dict(id='r',kind='route',module_ids=['r-d1']),
        dict(id='r-d1',kind='module',module_ids=[],overnight=dict(state='unknown'),evidence=[evidence],
             facts=[dict(key='activities',audience='customer',status='approved',value='住绒布',evidence=[evidence])])])
    prior=deepcopy(original)
    groups=dict(g='Sample night at B')
    corrected=correction.reviewed_graph(original,html,groups)
    assert original==prior and corrected['entities'][1]['overnight']['evidence'][0]['quote']==groups['g']
    with pytest.raises(ValueError):
        correction.reviewed_graph(corrected,html,groups)
    with pytest.raises(ValueError):
        correction.reviewed_graph(original,html+b'changed',groups)
    with pytest.raises(ValueError):
        correction.reviewed_graph(original,html,dict(g='Changed'))
    original['entities'].append(dict(id='other',module_ids=['r-d1']))
    with pytest.raises(ValueError):
        correction.reviewed_graph(original,html,groups)
