"""Verify execution history independently of the wording of a sales response.

Reads the isolated batch in read-only mode. Customer text stays in private
artifacts. This integrity report is not a sales quality score.
"""
import argparse
from collections import Counter
from hashlib import sha256
import json
from math import ceil
from pathlib import Path
import sqlite3


def read(path):
    return path.read_text(encoding='utf8')


def load(path):
    return json.loads(read(path))


def require(ok, reason):
    if not ok:
        raise ValueError(reason)


def stats(values):
    seq=sorted(v for v in values if v is not None)
    return {'count':len(seq),**({p:round(seq[ceil(k*len(seq))-1],3)
        for p,k in [('p50',.5),('p95',.95),('max',1)]} if seq else {})}


def check_prefix(messages, revision, guests):
    """Check what reached the model, including calls abandoned after a new arrival."""
    allowed=[(g['revision'],'[event_id='+i+'] '+g['content']) for i,g in guests if g['revision']<=revision]
    observed=[]
    for message in messages:
        if message['role']!='user':
            continue
        content=message['content']
        if content.startswith('[event_id='):
            observed.append(content)
        else:
            require(json.loads(content).get('origin')=='system_scheduler','Unknown guest event')
    require(bool(allowed) and bool(observed)
            and [text for _,text in allowed[-len(observed):]]==observed,
            'Missing latest guest event or injected speech')
    return len(observed)


def same_reception(original, final):
    """Completion can add the scheduler's checked flag to this exact payload."""
    return (original==final or
            ('silence_evaluation_checked' not in original and
             final.get('silence_evaluation_checked') is True and
             final=={**original,'silence_evaluation_checked':True}))


def audit_case(db, case, events, directory, manifest):
    cid=case['source_conversation_id']
    label=f'{cid}-B-1'
    tape=load(directory/(label+'.json'))
    require(tape['case']==case and tape['digest']==manifest['digest'] and
            tape['model_spec']==manifest['model_spec'] and tape['arrival_mode']=='timed',
            'Wrong tape, settings or version')
    session=tape['session_id']
    records=[(kind,json.loads(payload),created) for kind,payload,created in db.execute(
        'SELECT kind,payload,created_at FROM records WHERE owner=? ORDER BY created_at,id',(session,))]
    guests=[p for kind,p,_ in records if kind=='message' and p.get('role')=='user']
    logs=tape['arrival_log']
    require([(g['content'],g['occurred_at']) for g in guests]==[
        (e['input'],e['timestamp']) for e in events[:len(logs)]] and len(guests)==len(logs),
        'Lost or duplicated history')
    ids=[e['job_id'] for e in logs]
    jobs={job:(kind,status,json.loads(payload),json.loads(result))
          for job,kind,status,payload,result in db.execute(
          'SELECT id,kind,status,payload,result FROM jobs WHERE owner=?',(session,))}
    recovered=[a for a in logs if a.get('failed_job_id')]
    original={a['failed_job_id'] for a in recovered}
    require(not original.intersection(ids) and len(original)==len(recovered),'Duplicated recovery')
    for a in recovered:
        old=a['failed_job_id']
        backup=directory/(label+'.paused-'+str(a['index']))
        link=next((j for j in tape['continuations'] if j['after']==a['index']),None)
        require(link and sha256(backup.read_bytes()).hexdigest()==link['sha256']
                and load(backup)['dialogue'][-1]['job_id']==old and jobs[old][1]=='failed'
                and same_reception(jobs[old][2],jobs[a['job_id']][2]), 'Recovery is not bound to original failure')
    require(set(ids)|original=={i for i,j in jobs.items() if j[0]=='reception'} and len(set(ids))==len(ids),
            'An arrival is not accounted for exactly once')
    for g,i in zip(guests,ids):
        require(jobs[i][2]['revision']==g['revision'], 'Guest job revision mismatch')
    require(all(not reply.get('sent') for _,_,_,reply in jobs.values()),'A real delivery was recorded')
    committed=Counter()
    stale=Counter()
    intro=[]
    revision=None
    for kind,p,created in records:
        if kind=='message' and p.get('role')=='user':
            revision=p['revision']
            continue
        if kind in ('presentation','contact_invitation') or (kind=='message' and p.get('role')=='assistant'):
            require(not p.get('delivery_confirmed'),'External delivery')
            origin=(jobs[p['job_id']][2]['revision'] if p.get('job_id') else p.get('source_revision'))
            if origin!=revision:
                stale[kind]+=1
            committed[kind]+=1
            if kind=='presentation' and p['kind']=='introduction':
                intro.append(dict(product=p.get('product_id'),shown=len(p['shown_indices']),
                                  total=p.get('total_items'),complete=p.get('complete')))
    require(len(ids)<=len(events),'Extra guest events')
    turns=[o for o in tape['dialogue'] if 'input' in o]
    rows=[r for o in turns for r in [*o.get('interrupted',[]),o]]
    require([r['job_id'] for r in rows]==ids,'Timeline missing jobs')
    for r in rows:
        require(jobs[r['job_id']][1]==r['job_status'],'Stale result status')
    requests=sorted((directory/'requests'/label).glob('*.json'))
    guest_events=[(i,json.loads(p)) for i,p in db.execute(
        "SELECT id,payload FROM records WHERE owner=? AND kind='message' ORDER BY created_at,id",(session,))
        if json.loads(p).get('role')=='user']
    checked=0
    traced_jobs=set()
    for path in requests:
        traced=load(path)
        require(traced['job'] in jobs and traced['body']['model']==manifest['model_spec']['model']
                and sha256(json.dumps(traced['body'],ensure_ascii=False,sort_keys=True).encode()).hexdigest()
                ==traced['body_sha256'],'Request trace mismatch')
        traced_jobs.add(traced['job'])
        kind,_,job,_=jobs[traced['job']]
        if kind in ('reception','followup'):
            check_prefix(traced['body']['messages'],job['revision'],guest_events)
            checked+=1
    complete=bool(tape.get('customer_tape_complete') and tape.get('tail')
                  and len(guests)==len(events) and [o['input'] for o in turns]==case['turns'])
    failure=Counter(kind for kind,status,_,_ in jobs.values() if status=='failed' and kind!='evaluation')
    silent=Counter(o.get('terminal_action') or o['job_status'] for o in tape['dialogue']
                   if o.get('background_task',{}).get('kind')=='followup' and o['job_status']!='evaluation_pending')
    # The observer captures the body before the budget reservation. A
    # rejected final attempt is evidence of preparation only.
    blocked={o['job_id'] for step in tape['dialogue'] for o in [*step.get('interrupted',[]),step]
             if o.get('job_status')=='failed' and o.get('job_id') in traced_jobs
             and (o.get('error') or '').startswith('BudgetExhausted:') and 'no request sent' in o['error']}
    return dict(customer_tape_complete=complete,messages=len(guests),rounds=len(turns),
                recovery_attempts=len(recovered),
                request_snapshots=len(requests),budget_rejected=len(blocked),requests=len(requests)-len(blocked),
                checked_prefixes=checked,displayed=dict(committed),stale=dict(stale),intro=intro,
                outcomes=dict(Counter(jobs[i][1] for i in ids)),followup=dict(silent),failures=dict(failure)),rows,logs


def audit(folder,events):
    directory=folder/'frozen/D'
    m=load(directory/'manifest.json')
    cases=m['cases']
    ledger=load(folder/'settlement.json')
    output={}
    deliveries=[]
    arrivals=[]
    with sqlite3.connect((folder/'replays.db').resolve().as_uri()+'?mode=ro',uri=True) as db:
        for case in cases:
            key=str(case['source_conversation_id'])
            if not (directory/f'{key}-B-1.json').exists():
                continue
            record,rows,logs=audit_case(db,case,events[key],directory,m)
            output[key]=record
            deliveries.extend(r for r in rows if r['job_status']=='completed')
            arrivals.extend(logs)
        calls=db.execute("SELECT count(*) FROM records WHERE kind='cost'").fetchone()[0]
    complete=len(output)==len(cases) and all(record['customer_tape_complete'] for record in output.values())
    requests=sum(item['requests'] for item in output.values())
    require(requests==calls, 'Cannot reconcile traced requests and the billing ledger')
    return dict(digest=m['digest'],complete=complete,cases=output,
                first_pass_complete=complete and not any(v['failures'] for v in output.values()),
                request_snapshots=sum(item['request_snapshots'] for item in output.values()),
                budget_rejected=sum(item['budget_rejected'] for item in output.values()),
                actual_requests=requests,cost_records=calls,
                spent_cny=ledger['cost_and_reservations_cny'],unsettled=ledger['unresolved_request_count'],
                arrival_lag_s=stats(a['lag_s'] for a in arrivals),
                arrival_through_commit_s=stats(a['lag_s']+a['commit_s'] for a in arrivals if 'commit_s' in a),
                enqueue_duration_s=stats(a.get('commit_s') for a in arrivals),
                service_timings_s={key:stats(r['metrics'].get(key) for r in deliveries)
                    for key in ('first_effective_seconds','total_seconds')},
                queue_s=stats(r.get('queue_seconds') for r in deliveries))


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('batch',type=Path)
    parser.add_argument('messages',type=Path)
    args=parser.parse_args()
    result=audit(args.batch,load(args.messages))
    print(json.dumps(result,ensure_ascii=False,indent=2))
