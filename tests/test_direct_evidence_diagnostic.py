import json
from copy import deepcopy
import pytest
from beta.evidence_projection import compact_tool_history
from scripts.direct_evidence_diagnostic_20261211 import direct_messages


def test_resolved_history_preserves_complete_values_and_customer_text():
    fact={'text':'A detailed qualified source fact. '*40,'conditions':{'supplier':'one','unknown':None},'evidence':[{'source_id':'source','pointer':'p2'}]}
    messages=[{'role':'user','content':'My original question'},
        {'role':'tool','tool_call_id':'one','content':json.dumps({'facts':[fact,fact]},ensure_ascii=False)},
        {'role':'tool','tool_call_id':'two','content':json.dumps({'facts':[fact],'not_checked':['transport']},ensure_ascii=False)}]
    frozen=deepcopy(messages); compact=compact_tool_history(messages)
    assert len(json.dumps(compact)) < len(json.dumps(messages))
    resolved=direct_messages(compact)
    assert messages==frozen and resolved[0]==messages[0]
    for original,result in zip(messages[1:],resolved[1:]):
        assert result['tool_call_id']==original['tool_call_id']
        assert json.loads(result['content'])==json.loads(original['content'])


def test_missing_or_cyclic_reference_fails_without_inventing_a_fact():
    for definitions in ({},{'x':{'tool_value_ref':'x'}}):
        with pytest.raises(ValueError):
            direct_messages([{'role':'tool','content':json.dumps({'data':{'tool_value_ref':'x'},'tool_values_by_ref':definitions})}])
