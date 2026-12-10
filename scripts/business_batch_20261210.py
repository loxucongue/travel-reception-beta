"""Run a bounded frozen slice, at most two isolated replay processes.

Never retries a failed/pending paid turn. Missing outputs stop the batch.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor,wait,FIRST_COMPLETED
import json
import os
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1]


def main():
    p=argparse.ArgumentParser();p.add_argument('--tag',default='acceptance-v3')
    p.add_argument('--group',choices=['long_regression','historical_customer','route_matrix','new_holdout'])
    p.add_argument('--cases',nargs='*');p.add_argument('--repeat',type=int,default=1);p.add_argument('--terminal',action='store_true')
    a=p.parse_args();target=ROOT/'private/business-quality-20261210'/a.tag
    manifest=json.loads((target/'manifest.json').read_text('utf8'))
    cases=[c['source_conversation_id'] for c in manifest['cases'] if c.get('group')==a.group] if a.group else a.cases
    if not cases:raise ValueError('Select a nonempty frozen slice')
    known={c['source_conversation_id'] for c in manifest['cases']}
    if set(cases)-known:raise ValueError('Unknown case')
    stopfile=target/'STOP_NEW_CASES'
    if stopfile.exists():raise ValueError('Batch paused; inspect STOP_NEW_CASES before continuing')
    logdir=target/'batch-logs';logdir.mkdir(exist_ok=True)
    def one(cid):
        path=target/f'{cid}-B-{a.repeat}.json'
        if path.exists():
            data=json.loads(path.read_text('utf8'))
            if data.get('pending') or data.get('failure'):raise ValueError(f'{cid}: inspect interrupted trial')
            if not data.get('customer_tape_complete'):raise ValueError(f'{cid}: inspect partial trial')
        else:
            started=time.monotonic()
            with (logdir/f'{cid}-{a.repeat}.log').open('w',encoding='utf8') as out:
                subprocess.run([sys.executable,'scripts/business_acceptance_20261210.py','run','--tag',a.tag,'--case',str(cid),'--repeat',str(a.repeat)],
                    cwd=ROOT,env={**os.environ,'PYTHONIOENCODING':'utf-8'},stdout=out,stderr=subprocess.STDOUT,check=True,timeout=1800)
            data=json.loads(path.read_text('utf8'))
            if data.get('pending') or data.get('failure') or not data.get('customer_tape_complete'):
                raise ValueError(f'{cid}: trial incomplete; inspect checkpoint')
            print(json.dumps({'case':cid,'customer_turns':sum('input' in t for t in data['dialogue']),
                'seconds':round(time.monotonic()-started,1),'status':'recorded_not_yet_reviewed'}),flush=True)
        if a.terminal and not (target/f'{cid}-B-{a.repeat}-terminal.json').exists():
            with (logdir/f'{cid}-{a.repeat}-terminal.log').open('w',encoding='utf8') as out:
                subprocess.run([sys.executable,'scripts/business_acceptance_20261210.py','terminal','--tag',a.tag,'--case',str(cid),'--repeat',str(a.repeat)],
                    cwd=ROOT,env={**os.environ,'PYTHONIOENCODING':'utf-8'},stdout=out,stderr=subprocess.STDOUT,check=True,timeout=300)
        return cid
    todo=iter(cases);stopped=False
    with ThreadPoolExecutor(max_workers=2) as pool:
        active={pool.submit(one,cid):cid for cid in [next(todo,None),next(todo,None)] if cid is not None}
        while active:
            done,_=wait(active,return_when=FIRST_COMPLETED)
            for f in done:
                cid=active.pop(f)
                try:f.result()
                except Exception as exc:
                    stopped=True;print(json.dumps({'case':cid,'error':str(exc),'batch':'stop_new_cases'}),flush=True)
                if stopfile.exists():
                    stopped=True
                    print(json.dumps({'batch':'draining_inflight','reason':'STOP_NEW_CASES'}),flush=True)
                if not stopped and (following:=next(todo,None)) is not None:active[pool.submit(one,following)]=following
    if stopped:raise SystemExit(2)


if __name__=='__main__':main()
