from copy import deepcopy
from types import SimpleNamespace

import pytest

from beta.advisor_context import history_message, timing_sources, reply_origins
from scripts.replay_integrity import assert_wire_prefix, expected_dialogue


def test_history_source_framing_is_reversible_and_order_checked():
    rows = [SimpleNamespace(id=str(n),payload={'role':role,'content':content,**extra})
            for n,(role,content,extra) in enumerate([
                ('user','Between the 15th and 20th',{}),
                ('assistant','Only six days?',{}),
                ('assistant','Would the train work?',{'actor':'advisor'}),
                ('user','I can leave around the 15th.',{})])]
    before = deepcopy(rows)
    messages = [history_message(row) for row in rows]
    assert messages[0]['content']=='[event_id=0] Between the 15th and 20th'
    assert messages[1]['content']==rows[1].payload['content']
    assert messages[2]['content']==rows[2].payload['content']
    assert reply_origins(rows)==[{'position':2,'source':'assistant'},{'position':3,'source':'advisor'}]
    assert all(m['content'].endswith(r.payload['content']) for m,r in zip(messages,rows))
    assert rows==before
    body={'messages':[{'role':'system','content':'policy'},*messages]}
    assert_wire_prefix(body,expected_dialogue(rows))
    messages[1]['content']='[Assistant reply] '+rows[1].payload['content']
    with pytest.raises(ValueError):
        assert_wire_prefix(body,expected_dialogue(rows))


def test_date_sources_do_not_convert_other_events_into_duration_or_confirmation():
    trip={'dates':{'flight':{'state':'known','evidence':[
        {'source_id':'old','source_kind':'advisor_event','quote':'6 days'},
        {'source_id':'new','source_kind':'customer_event','quote':'leave around 15th'}]},
        'return':{'state':'inferred','evidence':[
        {'source_id':'other','source_kind':'customer_event','quote':'maybe'}]}}}
    sources=timing_sources(trip)
    assert sources['duration']=={'state':'unknown','guest_quote_event_ids':[]}
    assert sources['dates.flight']['guest_quote_event_ids']==['new']
    assert sources['dates.return']['state']=='inferred'
    assert sources['dates.flight']['guest_words']==['leave around 15th']
    trip['duration']={'state':'declined','evidence':[
        {'source_id':'n','source_kind':'customer_event','quote':'prefer not to say'}]}
    assert timing_sources(trip)['duration']=={'state':'declined','guest_quote_event_ids':['n']}


def test_quote_supplement_and_date_projection_do_not_change_calculation():
    from beta.presentation_context import model_tool_result
    result={'status':'success','financial_terms':[{'id':'room','kind':'room_supplement',
        'conditions':['single use only'],'amount':'120'}]}
    before=deepcopy(result)
    quote=model_tool_result('quote',{'party_size':3},result)
    scope=quote['charge_coverage']['room_supplement']
    assert scope['term_ids']==['room'] and 'amount due' in scope['not_established_by_party_size']
    assert result==before and quote['financial_terms']==before['financial_terms']
    shift=model_tool_result('calculate_dates',{'start':'2027-02-02','offset_days':7},
        {'status':'success','start':'2027-02-02','end':'2027-02-09'})
    assert shift['scope_of_result']['assumptions_from_caller']=={'start':'2027-02-02','offset_days':7}
    assert shift['end']=='2027-02-09'
