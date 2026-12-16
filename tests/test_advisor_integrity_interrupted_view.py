from hashlib import sha256
import json
import pytest

from scripts import advisor_integrity_view as chat
from scripts.advisor_integrity_metrics import coverage


def test_prefix_excludes_unapproved_timer_and_preserves_interruption(monkeypatch):
    tape = {'failure':'observation failed','label':'test','customer_tape_complete':True,
            'pending':True,'dialogue':[
              {'input':'hello','metrics':{'model_calls':[{}]}},
              {'job_status':'failed','error':'BudgetExhausted: Model budget exhausted; no request sent'}]}
    prepared = dict(turn='silence',case='test',body={},body_sha256=sha256(b'{}').hexdigest())
    recorded = [dict(turn=1),prepared]
    monkeypatch.setattr(chat,'rows',lambda directory:recorded)

    def check(prefix, snapshot, wires):
        assert 'failure' not in prefix and 'pending' not in prefix
        assert len(prefix['dialogue'])==len(wires)==1
        assert wires==[{'turn':1}]
        return {'1':['verified']}
    monkeypatch.setattr(chat,'by_turn', check)
    original=json.dumps(tape)
    assert chat.completed_before_budget_stop(tape,{},None)=={'1':['verified']}
    assert json.dumps(tape)==original
    prepared['case']='elsewhere'
    with pytest.raises(ValueError,match='Unexpected final request'):
        chat.completed_before_budget_stop(tape,{},None)
    recorded.append(prepared)
    with pytest.raises(ValueError,match='Unexpected request count'):
        chat.completed_before_budget_stop(tape,{},None)
    tape['dialogue'][-1]['error']='unknown transport failure'
    assert not chat.completed_before_budget_stop(tape,{},None)


def test_coverage_does_not_pool_attempts_or_include_unverified_examples():
    full=dict(cid=1,historical=True,observed=True,grade='可润色',examples={'example':2},
              metrics=dict(guest=3,requests=4,illustrations=2))
    partial=dict(full,observed=False,grade='中断',metrics=dict(guest=1),examples={'unverified':1})
    result=coverage([full,partial,dict(full,historical=False)])
    for text in ['1 位历史客户','2 次演练','1 次含完整尾段','4 个已完成客户轮次',
                 '只计含完整尾段的 3 轮','4 次模型请求','2 次附有示范','出现 1 种']:
        assert text in result
    assert coverage([])==''
