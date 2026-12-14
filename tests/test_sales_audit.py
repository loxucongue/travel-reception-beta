"""Verify that diagnosis tracks actual requests, independently of product keywords."""
import json
from scripts.sales_audit_20261214 import trace


def test_unpriced_trace_deduplicates_provider_history_and_ignores_guest_text(tmp_path):
    path=tmp_path/'requests'/'one'
    path.mkdir(parents=True)
    item={'quote_kind':'unpriced','missing':['applicable_recorded_price_band'],
          'optional_next_step':{'kind':'contact_invitation'},
          'cost_items_to_explain':{'facts':[{'id':'f'}]}}
    content=json.dumps(item)
    messages=[dict(role='user',content=content),dict(role='tool',tool_call_id='q',content=content)]
    for i in (1,2):
        (path/f'{i:03}.json').write_text(json.dumps(dict(body=dict(messages=messages),turn=1)),encoding='utf8')
    assert trace(tmp_path,'one')==[dict(request='001.json',turn=1,missing_band=True,
                                        optional_next_step=True,cost_evidence=True)]
