"""Generate an offline review from frozen rehearsals only. No scores from phrase matches."""
import argparse
from collections import Counter
import json
from math import ceil
from statistics import median

from scripts.replay_chat import build, load
from scripts.sales_gate_20261215 import ROOT, write
from scripts.sales_pair_report_20261215 import measure


def quantiles(values):
    data=sorted(v for v in values if v is not None)
    if not data:
        return None
    return dict(n=len(data),p50=median(data),p95=data[ceil(.95*len(data))-1],maximum=data[-1])


def collect(stage):
    path=ROOT/stage
    cases=load(path/'trial/cases.json')
    manifest=load(path/'trial/manifest.json')
    if cases!=manifest['cases']:
        raise ValueError('Cases differ from rehearsal')
    stats={}
    timing=[]
    for c in cases:
        cid=c['source_conversation_id']
        count=3 if stage=='risk' and 983001<=cid<=983006 else 1
        for i in range(1,count+1):
            label=f'{cid}-B-{i}'
            tape=load(path/'trial/D'/(label+'.json'))
            if tape['digest']!=manifest['digest'] or tape['case']!=c:
                raise ValueError(label)
            rows=tape['dialogue']
            if any(r['metrics'].get('sent') or any(t['result'].get('delivery_confirmed')
                   for t in r['tool_evidence']) for r in rows):
                raise ValueError('Check channel isolation')
            complete=(tape.get('customer_tape_complete') and not tape.get('pending')
                      and not tape.get('failure') and bool(tape.get('tail'))
                      and all(r['job_status']=='completed' or (r['job_status']=='cancelled' and
                              r.get('terminal_action')=='awaiting_human') for r in rows))
            if [r['input'] for r in rows if 'input' in r]!=c['turns']:
                complete=False
            timing.extend(r['metrics'] for r in rows if 'input' in r)
            stats[label]=dict(complete=bool(complete),failure=(tape.get('failure') or '').partition(':')[0],
                **measure(rows),
                intro=[t['result'].get('product_id') for r in rows for t in r['tool_evidence']
                       if t['name']=='present' and t['result'].get('kind')=='introduction'
                       and t['result'].get('items')],
                timing=dict(Counter(g['timing'] for g in tape.get('timing_audit',{}).get('gaps',()))),
                recoveries=dict(Counter(t['result'].get('reason') for r in rows for t in r['tool_evidence']
                                        if t['result'].get('status') in ('invalid_arguments','not_applicable'))))
    return dict(cases=stats,distinct_cases=len(cases),digest=manifest['digest'],
                cost=load(path/'settlement.json'),incoming=len(timing),
                total_seconds=quantiles(r.get('total_seconds') for r in timing),
                first_effective=quantiles(r.get('first_effective_seconds') for r in timing))


def report(stage):
    path=ROOT/stage
    metrics=collect(stage)
    write(path/'outcomes.json',metrics)
    notes=load(path/'notes.json')
    threads=[]
    for c in load(path/'trial/cases.json'):
        cid=c['source_conversation_id']
        versions=[]
        for label,review in metrics['cases'].items():
            if int(label.split('-')[0])!=cid:
                continue
            name,status,summary,details=notes[label]
            if not review['complete']:
                status='bad'
                summary='本次演练未完成。'+summary
            versions.append(dict(file='trial/D/'+label+'.json',label='第'+label.split('-')[-1]+'次',
                                 status=status,summary=summary,notes=details))
        for earlier in ['sales','pair']:
            file=f'trial/D/{cid}-B-1.json'
            target=ROOT/earlier
            if target==path or not (target/file).exists():
                continue
            if earlier=='pair':
                note=load(target/'notes.json')[str(cid)]
            else:
                _,status,summary,details=load(target/'notes.json')[f'{cid}-B-1']
                note=dict(status=status,summary=summary,notes=details)
            versions.append(dict(file='../'+earlier+'/'+file,label='第二批' if earlier=='sales' else '首批',**note))
        threads.append(dict(name=name,id=cid,history=c['privacy_review']=='reviewed' and any(e.get('direction')=='outgoing' and e.get('private') is False for e in c.get('timeline',[])),
                            versions=versions))
    index=path/'review-chat.json'
    write(index,dict(threads=threads))
    build(index)
    print(json.dumps({k:v for k,v in metrics.items() if k not in ('cases','cost')},ensure_ascii=False))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('stage',choices=['sales','risk','accept'])
    report(cli.parse_args().stage)
