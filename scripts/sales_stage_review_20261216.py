"""Generate an offline review from frozen rehearsals only. No scores from phrase matches."""
import argparse
from collections import Counter
import json
from math import ceil
from statistics import median

from scripts.replay_chat import build, load, resolved_rows
from scripts.sales_gate_20261215 import ROOT, write
from scripts.sales_pair_report_20261215 import measure


def quantiles(values):
    data=sorted(v for v in values if v is not None)
    if not data:
        return None
    return dict(n=len(data),p50=median(data),p95=data[ceil(.95*len(data))-1],maximum=data[-1])


def policy_cancel(row):
    return ('input' not in row and row['job_status']=='cancelled'
            and row['metrics'].get('reason')=='current_policy' and row['metrics'].get('sent') is False
            and not row.get('output') and not row.get('tool_evidence'))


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
            rows=resolved_rows(tape['dialogue'])
            if any(r['metrics'].get('sent') or any(t['result'].get('delivery_confirmed')
                   for t in r['tool_evidence']) for r in rows):
                raise ValueError('Check channel isolation')
            complete=(tape.get('customer_tape_complete') and not tape.get('pending')
                      and not tape.get('failure') and bool(tape.get('tail'))
                      and all(r['job_status']=='completed' or policy_cancel(r) or (r['job_status']=='cancelled' and
                              r.get('terminal_action')=='awaiting_human') for r in rows))
            if [r['input'] for r in rows if 'input' in r]!=c['turns']:
                complete=False
            timing.extend(r['metrics'] for r in rows if 'input' in r)
            stats[label]=dict(complete=bool(complete),failure=(tape.get('failure') or '').partition(':')[0],
                **measure(rows),timer_deferrals=len(tape['dialogue'])-len(rows),policy_cancellations=sum(map(policy_cancel,rows)),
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
        # A successful first attempt must not hide a later critical miss.
        if len(versions)>1:
            versions.sort(key=lambda entry: ['bad','warn','good'].index(entry['status']))
        else:
            versions[0]['label'] = '修正复测' if stage=='repair' else '本轮'
        for earlier in (['repair','risk'] if stage=='language' else ['risk','sales','pair'] if stage=='repair' else ['sales','pair']):
            file=f'trial/D/{cid}-B-1.json'
            target=ROOT/earlier
            if target==path or not (target/file).exists():
                continue
            if earlier=='pair':
                note=load(target/'notes.json')[str(cid)]
            else:
                _,status,summary,details=load(target/'notes.json')[f'{cid}-B-1']
                note=dict(status=status,summary=summary,notes=details)
            versions.append(dict(file='../'+earlier+'/'+file,label={'repair':'修正复测','risk':'第三批','sales':'第二批','pair':'首批'}[earlier],**note))
        if c.get('simulated_fields'):
            for view in versions:
                view['summary'] += ' 末轮号码为测试占位，不能据此判断转化。'
        threads.append(dict(name=name,id=cid,history=c['privacy_review']=='reviewed' and any(e.get('direction')=='outgoing' and e.get('private') is False for e in c.get('timeline',[])),
                            versions=versions))
    if set(metrics['cases']) != set(notes):
        raise ValueError('Review does not match all runs')
    threads.sort(key=lambda thread: ['bad','warn','good'].index(thread['versions'][0]['status']))
    index=path/'review-chat.json'
    write(index,dict(threads=threads))
    build(index)
    print(json.dumps({k:v for k,v in metrics.items() if k not in ('cases','cost')},ensure_ascii=False))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('stage',choices=['sales','risk','repair','language','accept'])
    report(cli.parse_args().stage)
