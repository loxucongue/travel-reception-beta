"""Reconcile one explicitly funded replay batch; raw dialogue stays private."""
import argparse,json,sqlite3,html
from pathlib import Path
from datetime import datetime
from statistics import median


def main():
    p=argparse.ArgumentParser();p.add_argument('--jobs',nargs='+',required=True)
    p.add_argument('--budget',required=True);p.add_argument('--out',required=True)
    args=p.parse_args();auth=json.loads(Path(args.budget).read_text(encoding='utf8'))
    root=Path('private/lifecycle-20261202')
    source=json.loads((root/'replay-candidates-private.json').read_text(encoding='utf8'))
    corpus={c['id']:c for c in source['cases']};rows=[];pages=[]
    review_path=Path(args.out).parent/'developer-review.json'
    reviews={r['job']:r for r in json.loads(review_path.read_text(encoding='utf8'))['reviews']} if review_path.exists() else {}
    with sqlite3.connect('file:private/real-acceptance.db?mode=ro',uri=True) as db:
        db.execute('BEGIN')
        budget=json.loads(db.execute("select payload from records where id='model-budget'").fetchone()[0])
        boundary=datetime.fromisoformat(auth['authorization']['authorized_at']).replace(tzinfo=None).isoformat(sep=' ')
        costs=[json.loads(r[0]) for r in db.execute("select payload from records where kind='cost' and created_at>=?",(boundary,))]
        paid=sum(c.get('charged_cny',0) for c in costs)
        reserved=sum(c['reserved_cny'] for c in costs if c['status']!='settled_upper_bound')
        delta=budget['reserved_cny']-auth['authorization']['spent_at_start']
        if abs(paid+reserved-delta)>0.000001:raise ValueError('Costs do not reconcile')
        started_cases=set();recorded_cases=set()
        for raw, in db.execute("select payload from records where kind='evaluation_checkpoint'"):
            checkpoint=json.loads(raw)
            session_row=db.execute('select payload from records where id=?',(checkpoint['session_id'],)).fetchone()
            if not session_row:continue
            case_id=json.loads(session_row[0]).get('case_id')
            if case_id not in corpus:continue
            count=sum('input' in turn for turn in checkpoint['dialogue'])
            if count:started_cases.add(case_id)
            if count==len(corpus[case_id]['turns']):recorded_cases.add(case_id)
        coverage={'eligible_text_conversations':len(corpus),'unique_started':len(started_cases),
            'unique_recorded_to_end':len(recorded_cases),'not_recorded_to_end':len(corpus)-len(recorded_cases),
            'meaning':'Across retained local replay checkpoints, including earlier authorizations. Recording to the end includes waiting after handoff and is not a quality pass. Remote source completeness is not verified.'}
        for jid in args.jobs:
            job=db.execute('select status,result,error from jobs where id=?',(jid,)).fetchone()
            receipt=json.loads((root/f'population-{jid}.json').read_text(encoding='utf8'))
            for raw, in db.execute("select payload from records where kind='evaluation_checkpoint' and owner=?",(jid,)):
                case=json.loads(raw);session=json.loads(db.execute('select payload from records where id=?',(case['session_id'],)).fetchone()[0])
                original=corpus[session['case_id']];turns=[t for t in case['dialogue'] if 'input' in t]
                release=json.loads(db.execute('select payload from records where id=?',(session['release_id'],)).fetchone()[0])
                model={k:v for k,v in release.get('model_spec',{}).items() if k in ('model','thinking','reasoning_effort')}
                scored=db.execute("select payload from records where kind='evaluation_case' and owner=?",(jid,)).fetchall()
                score=next((json.loads(r[0]) for r in scored if json.loads(r[0]).get('session_id')==case['session_id']),{})
                durations=[t['metrics']['total_seconds'] for t in turns if t.get('output') and 'total_seconds' in t.get('metrics',{})]
                first=[t['metrics']['first_effective_seconds'] for t in turns if t.get('output') and t.get('metrics',{}).get('first_effective_seconds') is not None]
                rows.append({'job':jid,'runtime':receipt['runtime']['sha256'],'conversation':original['source_conversation_id'],
                    'provider':receipt['provider'],'thinking':receipt['thinking'],
                    'model':model,
                    'repeat':score.get('repeat'),'held_out':score.get('held_out'),
                    'expected':len(original['turns']),'recorded':len(turns),
                    'answers':sum(bool(t.get('output')) for t in turns),
                    'awaiting_human':sum(t.get('terminal_action')=='awaiting_human' for t in turns),
                    'job_status':job[0],'failure':case.get('failure'),
                    'model_assessment':({k:v for k,v in score['model_assessment'].items()
                        if k in ('acceptable','critical_failure')} if score.get('model_assessment') else None),
                    'review':reviews.get(jid,{}).get('result','pending_developer_review'),
                    'timing':{'measured_answers':len(durations),'median_total_seconds':median(durations) if durations else None,
                              'maximum_total_seconds':max(durations) if durations else None,
                              'median_first_effective_seconds':median(first) if first else None}})
                pages.append('<h2>'+html.escape(str(original['source_conversation_id'])+' / '+jid)+'</h2>')
                if score.get('model_assessment'):
                    pages.append('<details><summary>Untrusted automated assessment — retained separately from developer review</summary><pre>'+
                        html.escape(json.dumps(score['model_assessment'],ensure_ascii=False,indent=2))+'</pre></details>')
                for n,t in enumerate(turns,1):
                    view={'dates':t.get('trip',{}).get('dates'),'party_size':t.get('trip',{}).get('party_size'),
                        'tools':t.get('tool_evidence',[])}
                    pages.append('<h3>'+str(n)+'</h3><pre>'+html.escape(t['input'])+'</pre><blockquote>'+html.escape(t.get('output',''))+'</blockquote><details><summary>State and evidence</summary><pre>'+html.escape(json.dumps(view,ensure_ascii=False,indent=2))+'</pre></details>')
    result={'authorization':auth['authorization'],'cost_estimate':paid,'unsettled_reservations':reserved,
        'total':delta,'remaining':auth['task_stop_at_reserved_cny']-budget['reserved_cny'],'requests':len(costs),
        'ledger_reconciled':True,'coverage':coverage,'rows':rows,'quality_gate':'not_passed','deployed':False}
    out=Path(args.out);out.parent.mkdir(parents=True,exist_ok=True);out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf8')
    private=Path('private')/(out.stem+'-dialogues.html')
    private.write_text('<!doctype html><meta charset="utf-8"><title>Internal lifecycle review</title><style>body{max-width:1000px;margin:32px auto;font:16px/1.7 system-ui}pre,blockquote{white-space:pre-wrap;overflow-wrap:anywhere}</style><h1>Internal review — customer data, not for publication</h1>'+''.join(pages),encoding='utf8')
    print(json.dumps({k:v for k,v in result.items() if k!='authorization'},ensure_ascii=False))


if __name__=='__main__':main()
