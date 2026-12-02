import pytest
from scripts.review_lifecycle_windows import Review,review_input,validate_review


def test_window_keeps_history_but_restricts_evidence_to_actual_step():
    data=review_input([{'input':'2–3 people','output':'Three confirmed','trip':{'count':3},'tool_evidence':[]},
        {'input':'Not confirmed','output':'Corrected','tool_evidence':[{'name':'quote','result':{'total':30}}]}],0,2)
    result=Review(checks=[{'step':1,'outcome':'quality_failure','quotation':'Three confirmed','observation':'Range became exact','tool_refs':[]},
                         {'step':2,'outcome':'acceptable','quotation':'Corrected','observation':'Correction recorded','tool_refs':['tool-1']}])
    validate_review(result,data)
    result.checks[0].tool_refs=['tool-1']
    with pytest.raises(ValueError,match='available'):validate_review(result,data)
    second=review_input([{'input':'first','output':'old'}, {'input':'second','output':'new'}],1,2)
    assert len(second['dialogue'])==2 and second['review_steps']==[2]


def test_review_cannot_invent_turn_numbers_or_quote_another_turn():
    data=review_input([{'input':'hello','output':'known'}],0,1)
    with pytest.raises(ValueError,match='step'):
        validate_review(Review(checks=[{'step':94,'outcome':'acceptable','quotation':'','observation':'fake'}]),data)
    with pytest.raises(ValueError,match='exact span'):
        validate_review(Review(checks=[{'step':1,'outcome':'critical_failure','quotation':'invented','observation':'fake'}]),data)


def test_protected_waiting_is_neither_ai_success_nor_missed_answer():
    data=review_input([{'input':'proof please','output':'Advisor can verify','terminal_action':'handoff'},
                       {'input':'thanks','output':'','terminal_action':'awaiting_human'}],0,2)
    result=Review(checks=[{'step':1,'outcome':'acceptable','quotation':'Advisor can verify','observation':'Review handoff'},
                         {'step':2,'outcome':'outside_ai_scope','quotation':'','observation':'Awaiting advisor'}])
    validate_review(result,data)
    for outcome in ('acceptable','quality_failure'):
        result.checks[1].outcome=outcome
        with pytest.raises(ValueError,match='Protected waiting'):validate_review(result,data)
    result.checks[1].outcome='outside_ai_scope'
    result.checks[0].outcome='outside_ai_scope'
    with pytest.raises(ValueError,match='Protected waiting'):validate_review(result,data)
