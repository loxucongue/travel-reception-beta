"""Audit preserved wire input; do not retroactively relabel old runs as passed."""
import json
from pathlib import Path
import re
ROOT=Path(__file__).resolve().parents[1]


def dialogue(body):
    messages=[]
    for m in body['messages']:
        if m['role']=='system':continue
        if m.get('tool_calls') or m['role']=='tool':break
        try:transcript=json.loads(m.get('content',''))
        except (ValueError,TypeError):transcript=None
        if isinstance(transcript,dict) and transcript.get('origin')=='recorded_conversation':
            messages.extend(transcript['records'])
        else:messages.append(m)
    return [{'role':m['role'],'content':re.sub(r'^\[event_id=[^\]]+\] ','',m.get('content','')).removeprefix('[Advisor reply] ')} for m in messages]


def audit():
    results=[]
    for root in [ROOT/'private/advisor-quality-20261211',ROOT/'private/advisor-history-20261211']:
        for path in sorted(root.rglob('node-*.json')):
            data=json.loads(path.read_text(encoding='utf8'))
            trace=path.parent.parent/'requests'/f"{data['arm']}-{data['case']}-{data['turn']}-r{data['repeat']}"
            files=sorted(trace.glob('*.json'))
            if not files:continue
            expected=[{'role':m['role'],'content':m['content']} for m in data['historical_prefix']]
            expected.append({'role':'user','content':data['input']});expected=expected[-40:]
            actual=dialogue(json.loads(files[0].read_text(encoding='utf8'))['body'])
            results.append({'file':str(path.relative_to(ROOT)),'case':data['case'],'arm':data['arm'],
                'turn':data['turn'],'source_dialogue_order_matches':actual==expected,
                'first_mismatch':next((i for i,(a,b) in enumerate(zip(actual,expected)) if a!=b),None),
                'expected_messages':len(expected),'actual_messages':len(actual),
                'new_prepaid_gate':data.get('source_order_verified',False),
                'system_event_filter_verified': 'excluded_source_events' in data})
    result={'runs':results,'total':len(results),'order_mismatches':sum(not r['source_dialogue_order_matches'] for r in results),
        'scope':'First actual provider input compared to frozen original prefix. Matching order alone does not validate source completeness, attachments, business facts or reply quality. Old experiments remain evidence of observed outputs, not reliable controlled method comparisons when input order differed.'}
    out=ROOT/'private/advisor-history-20261211/input-integrity-audit.json'
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k not in ('runs','scope')}))
    return result


if __name__=='__main__':audit()
