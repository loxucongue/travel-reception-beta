"""Evidence denominator, unsupported comparisons and links in offline review."""
from pathlib import Path

import pytest

from scripts.advisor_validation_brief import comparison, quantiles, metrics, route_links


def test_each_comparison_counts_independent_guests_with_same_task_only():
    sample={'1':[['更好','a'],['相当','b'],['较差','c'],['相当','d']],
            '2':[['不可比','no action'],['相当','b'],['较差','c'],['相当','d']],
            '3':[['相当','a'],['相当','b'],['较差','c'],['较差','d']]}
    d=comparison(sample,[1,2,3])
    assert d[0]['comparable']==2 and d[0]['conclusion']=='样本不足'
    assert d[1]['conclusion']=='小样本接近'
    assert all(r['conclusion']=='未达到' for r in d[2:])
    with pytest.raises(ValueError):
        comparison(sample, [1,2,3,4])
    sample['3'][0]=['更好','']
    with pytest.raises(ValueError):
        comparison(sample,[1,2,3])


def test_no_missing_first_answer_imputation_or_cherry_picked_partial_conversation():
    data=dict(observed=True,critical=False,grade='可用',metrics={'guest':3,'requests':6},
              first=[2,5,None],finish=[2,7,13])
    summary=metrics([data,{**data,'grade':'中断','observed':False,'first':[0]}])
    assert summary['attempts']==2 and summary['observed']==1 and summary['input_turns']==3
    assert summary['first']=={'n':2,'p50':2,'p95':5}
    assert summary['complete']=={'n':3,'p50':7,'p95':13}
    assert quantiles([])['p95'] is None
    with pytest.raises(ValueError):
        quantiles([2,float('inf')])


def test_link_targets_protected_by_route_id_and_frozen_input(tmp_path):
    old=tmp_path/'before'
    new=tmp_path/'after'
    old.write_text('setup();show(0,0);','utf8')
    route_links(old,new)
    assert 'route.id===dest' in new.read_text('utf8')
    assert 'show(0,0)' in old.read_text('utf8')
    old.write_text('new template','utf8')
    with pytest.raises(ValueError):
        route_links(old,new)


def test_brief_does_not_render_customer_input_as_markup():
    source=(Path(__file__).parents[1]/'scripts'/'advisor_validation_brief.html').read_text('utf8')
    assert 'innerHTML' not in source and "connect-src 'none'" in source
    assert source.count('__BRIEF_DATA__')==1
