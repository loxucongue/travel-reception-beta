import json
from copy import deepcopy
from beta.evidence_projection import compact_evidence
from beta.catalog_actions import read_call


def test_projection_reconstructs_every_fact_scope_unknown_and_source():
    evidence = {'source_id':'supplier/source.pdf', 'pointer':'/pages/25', 'sha256':'a'*64,
                'quote':'Source excerpt '*40, 'source_kind':'business_document'}
    payload = {'items':[{'id':str(i), 'facts':[{'value':i if i%2 else None,
        'scope':{'product_ids':[str(i)]}, 'state':'unknown' if i%2==0 else 'known',
        'evidence':[evidence]}]} for i in range(20)]}
    original=deepcopy(payload); projected=compact_evidence(payload)
    def expand(value):
        if isinstance(value,list):return [expand(v) for v in value]
        if isinstance(value,dict):
            if set(value)=={'evidence_ref'}:return projected['evidence_by_ref'][value['evidence_ref']]
            return {k:expand(v) for k,v in value.items()}
        return value
    assert expand(projected['data'])==original==payload
    assert len(json.dumps(projected)) < len(json.dumps(payload))*.5
    assert compact_evidence({'status':'insufficient_data','unknown':['price']})=={'status':'insufficient_data','unknown':['price']}


def test_date_tool_distinguishes_elapsed_from_inclusive_days():
    snapshot={'config':{'tools':['calculate_dates']},'rules':[], 'catalog':{'entities':[]}}
    result=read_call(snapshot,'calculate_dates',{'start':'2027-03-26','end':'2027-04-05'})
    assert result['days']==10 and result['inclusive_calendar_days']==11
    result=read_call(snapshot,'calculate_dates',{'start':'2027-03-26','end':'2027-03-26'})
    assert result['days']==0 and result['inclusive_calendar_days']==1
    result=read_call(snapshot,'calculate_dates',{'start':'2027-04-05','end':'2027-03-26'})
    assert result['days']==-10 and result['inclusive_calendar_days'] is None
