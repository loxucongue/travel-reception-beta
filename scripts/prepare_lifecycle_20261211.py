"""Prepare source tapes; sampling flags never become runtime semantics."""
import json,hashlib,sys
from collections import Counter
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.build_lifecycle_replays import build
OUT=ROOT/'private/lifecycle-20261211'

def main():
    data=json.loads((OUT/'source-private.json').read_text('utf8'))
    result=build(data)
    original={r['id']:r for r in data['messages']}
    reviewed_ids=set()
    old=ROOT/'private/business-quality-20261210/report.json'
    if old.exists():
        reviewed_ids={str(c['case']) for c in json.loads(old.read_text('utf8'))['cases']}
    for case in result['cases']:
        for event in case['timeline']:
            event['attribution']=original[event['source_event']].get('attribution','unknown')
        case['complete_source_timeline']=False
        case['source_completeness']='All locally retained events within fixed ID boundary; platform history not verified'
        case['incoming_attachment_count']=sum(e['attachment_count'] for e in case['timeline'] if e['direction']=='incoming' and not e['private'])
        case['has_human_reply']=any(e['attribution'] in ['manual','inferred_human'] and not e['private'] and e['direction']=='outgoing' for e in case['timeline'])
        case['previously_exercised']=str(case['source_conversation_id']) in reviewed_ids
        case['selection_hash']=hashlib.sha256(('calibration-20261211:'+str(case['source_conversation_id'])).encode()).hexdigest()
    (OUT/'population-private.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    eligible=[c for c in result['cases'] if 3<=len(c['turns'])<=16 and not c['incoming_attachment_count'] and not c['previously_exercised']]
    eligible.sort(key=lambda c:c['selection_hash'])
    # Human review selects across route, history length, progress and language.
    # These are preview candidates, not an automatic quality or nationality label.
    preview=[{'id':c['source_conversation_id'],'turns':c['turns'],'times':c['turn_times'],
              'human_reply':c['has_human_reply']} for c in eligible[:100]]
    (OUT/'selection-preview-private.json').write_text(json.dumps(preview,ensure_ascii=False,indent=2),'utf8')
    summary={**result['inventory'],'eligible_unseen_text_only_3_to_16_turns':len(eligible),
             'with_incoming_attachment':sum(c['incoming_attachment_count']>0 for c in result['cases']),
             'public_reply_attributions':dict(Counter(e['attribution'] for c in result['cases'] for e in c['timeline'] if not e['private'] and e['direction']=='outgoing'))}
    (OUT/'population-summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2),'utf8')
    print(json.dumps(summary,ensure_ascii=False))

if __name__=='__main__':main()

