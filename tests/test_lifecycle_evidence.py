import json
from copy import deepcopy
from beta.evidence_projection import compact_evidence


def test_date_exclusions_compact_losslessly_without_sorting_or_deduplication():
    from datetime import date,timedelta
    import json
    days=[(date(2027,1,1)+timedelta(days=i)).isoformat() for i in range(90)]
    days+=days[:10]  # Preserve duplicates and order, not just equivalent sets.
    raw={'offers':[{'eligibility':{'excluded_dates':days}} for _ in range(4)]}
    result=compact_evidence(raw)
    assert len(json.dumps(result))<len(json.dumps(raw))/2
    assert len(result['date_lists_by_ref'])==1
    for offer in result['data']['offers']:
        packed=result['date_lists_by_ref'][offer['eligibility']['excluded_dates']['date_list_ref']]
        expanded=[]
        for start,end in packed['inclusive_ranges']:
            day=date.fromisoformat(start)
            while day<=date.fromisoformat(end):
                expanded.append(day.isoformat());day+=timedelta(days=1)
        assert expanded==days and packed['count']==len(days)
    assert raw['offers'][0]['eligibility']['excluded_dates']==days
    bad={'excluded_dates':['2027-01-01','unknown','2027-01-02','2027-01-03']}
    assert compact_evidence(bad)==bad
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


def test_repeated_applicable_rules_are_lossless_with_distinct_scopes_and_order():
    shared={'key':'notice','value':'Conditional advice '*80,'scope':{'service_modes':['sales']},
            'evidence':[{'source_id':'policy','quote':'source '*20}]}
    exception={**deepcopy(shared),'scope':{'product_ids':['route-b']},'value':False}
    raw={'options':[{'id':str(i),'applicable_rules':[shared,exception,shared],
         'facts':[{'value':None,'state':'unknown','evidence':[{'source_id':'doc','pointer':'/p/1'}]}]} for i in range(5)]}
    before=deepcopy(raw)
    packed=compact_evidence(raw)
    def expand(value):
        if isinstance(value,list):return [expand(v) for v in value]
        if isinstance(value,dict):
            if set(value)=={'rule_ref'}:return packed['rules_by_ref'][value['rule_ref']]
            if set(value)=={'evidence_ref'}:return packed['evidence_by_ref'][value['evidence_ref']]
            return {k:expand(v) for k,v in value.items()}
        return value
    assert len(packed['rules_by_ref'])==2
    assert expand(packed['data'])==before==raw
    assert len(json.dumps(packed))<len(json.dumps(raw))/2
