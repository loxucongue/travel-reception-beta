"""Development assurance: inputs and delivery evidence, no network or grading."""
from copy import deepcopy
from types import SimpleNamespace

import pytest
from beta.advisor_context import conversation_focus
from beta.catalog_runtime import system_context
from beta.catalog_service import CatalogService, overnight_sequence
from beta.source_reply import approved_coverage, coverage_line
from scripts.advisor_sequence_20261216 import build, revise, stay_order
from scripts.tibet_decisions_20261216 import SOURCE


def schedule(labels):
    days = [dict(day=i, overnight=dict(value=v, state='known' if v else 'unknown',
                 evidence=[{'pointer':str(i)}] if v else []))
            for i, v in enumerate([*labels, None], 1)]
    return {'days': days, 'overnight_sequence': overnight_sequence(days, len(days))}


@pytest.mark.parametrize('labels',[
    ['L', 'L', 'P', 'L'], ['A', 'L', 'L', 'P', 'L', 'L'], ['L', 'P', 'L']])
def test_return_night_is_separate_and_keeps_every_source(labels):
    route = schedule(labels)
    before = deepcopy(route)
    text, evidence = stay_order(route)
    assert [e['pointer'] for e in evidence] == [str(i) for i in range(1, len(labels)+1)]
    assert text.count('晚 L')==2 and text.index('晚 L') < text.index('晚 P') < text.rindex('晚 L')
    assert route==before


@pytest.mark.parametrize('labels', [['L','L','P'], ['L',None,'L'], [], ['L','P','A']])
def test_no_evidence_for_return_means_no_extra_sequence(labels):
    assert stay_order(schedule(labels)) is None


def test_no_partial_or_unsourced_itinerary():
    route=schedule(['L','L','P','L'])
    route['days'][1]['overnight']['evidence'] = []
    assert stay_order(route) is None
    route=schedule(['L','L','P','L'])
    route['days'][0]['day']=2
    assert stay_order(route) is None


@pytest.fixture(scope='module')
def comparison():
    if not SOURCE.exists():
        pytest.skip('Private development snapshot required')
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv('MODEL_PROFILES','{}')
        original=build()
        before=deepcopy(original)
        new=revise(original)
        assert original==before and new['trial_only']
        return original,new


def test_fare_copy_is_scoped_and_invalidated_on_change(comparison):
    before,after=comparison
    for key in ['prices','financial_terms','materials','introductions','rules']:
        assert before['catalog'][key]==after['catalog'][key]
    for key in ['model_spec','tool_contracts','execution_contract']:
        assert before[key]==after[key]
    for key in ['policy','modes','tools']:
        assert before['config'][key]==after['config'][key]
    config=after['config']
    public=CatalogService(after['catalog'],mode='sales').entities['au-cn-l8']
    found=approved_coverage(config,'sales',public,'zh')
    assert set(found)=={'included','excluded'}
    assert '拉日鐵路票' in coverage_line('included',found['included'],'zh')
    assert '往返西藏' in coverage_line('excluded',found['excluded'],'zh')
    assert '未含 不含' not in coverage_line('excluded',found['excluded'],'zh')
    assert not approved_coverage(config,'sales',public,'en')
    assert not approved_coverage(config,'platform',public,'zh')
    changed=deepcopy(public)
    next(f for f in changed['facts'] if f['key']=='excluded')['qualifying_facts'].clear()
    assert 'excluded' not in approved_coverage(config,'sales',changed,'zh')


def test_chronology_in_final_context_stays_product_specific(comparison):
    _,snap=comparison
    history=[SimpleNamespace(id='msg',payload={'role':'user','content':'想比較一下'})]
    ctx={'trip':{'selected_route':{'state':'known','value':'au-cn-p11'}},
         'method_entity_ids':['au-cn-p9'], 'conversation_focus':conversation_focus(history)}
    _,data=system_context(snap,'sales',ctx)
    limits=data['conversation_focus']['product_limits_for_reply']
    by_product={p['product_id']:p['conditions'][0] for p in limits}
    p11,p9=by_product['au-cn-p11'],by_product['au-cn-p9']
    assert p11.index('第4～6晚 拉萨') < p11.index('第8晚 绒布') < p11.index('第10晚 拉萨')
    assert '第8晚 拉萨' in p9 and '第10晚' not in p9
    assert '第8晚 绒布' not in p9


def test_no_blind_or_new_route_in_connection_recovery():
    from scripts.advisor_reconnect_20261216 import verify_failed
    with pytest.raises(ValueError,match='Out of scope'):
        verify_failed(1535)
