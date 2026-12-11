from copy import deepcopy
import json
from scripts.history_projection_trial_20261211 import recorded_history


def test_keeps_words_roles_and_current_tool_protocol():
    prior=[{'role':'user','content':'Leave April15–20'},
           {'role':'assistant','content':'Your holiday is six days'}]
    tail=[{'role':'user','content':'Leave around April15'},
          {'role':'assistant','content':'','tool_calls':[{'id':'q','type':'function','function':{'name':'read_catalog','arguments':'{}'}}]},
          {'role':'tool','tool_call_id':'q','content':'{"status":"success"}'}]
    messages=prior+tail;original=deepcopy(messages);result=recorded_history(messages)
    assert messages==original
    assert json.loads(result[0]['content'])['records']==prior
    assert result[1:]==tail
    assert json.loads(result[0]['content'])['customer_message'] is False


def test_first_customer_message_stays_unchanged():
    assert recorded_history([{'role':'user','content':'Hello'}])==[{'role':'user','content':'Hello'}]


def test_system_prefix_is_never_downgraded():
    messages=[{'role':'system','content':'Policy'},{'role':'user','content':'Hello'}]
    assert recorded_history(messages)==messages
