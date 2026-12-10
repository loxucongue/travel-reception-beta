"""Optional offline Flash assessment of completed tapes; never alters an answer."""
import argparse
import asyncio
import hashlib
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_quality_20261210 import OUT,URL,read,write
from scripts import causal_replay_20261209 as replay
from beta.db import Record
from beta.evaluation import assess_case
from beta.providers import Provider


async def run(args):
    target=OUT/args.tag;manifest=read(target/'manifest.json')
    for p,h in manifest['files'].items():
        if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h:raise ValueError('Frozen input changed: '+p)
    path=target/f'{args.case}-B-{args.repeat}-assessment.json'
    if path.exists():raise ValueError('Assessment already attempted; preserve evidence')
    tape=read(target/f'{args.case}-B-{args.repeat}.json')
    if not tape.get('customer_tape_complete'):raise ValueError('Incomplete tape')
    terminal=target/f'{args.case}-B-{args.repeat}-terminal.json'
    outputs=read(terminal)['dialogue'] if terminal.exists() else tape['dialogue']
    replay.OUT=target;replay.URL=URL;sessions=replay.configure()
    with sessions() as db:snapshot=db.get(Record,manifest['release_id']).payload
    case={**tape['case'],'rubric':tape['case'].get('rubric','Evaluate the complete consultation against the Dec10 business-impact standard. Minor wording is not failure; no contact obtained is not failure. Check quotes, benefits, customer facts, voluntary contact, handoff and any due silence action against inspected sources.')}
    data={'status':'pending','scope':'Model-assisted assessment only; independent developer review required','source':tape['label']}
    write(path,data)
    try:
        data['verdict']=await assess_case(Provider,snapshot['config']['provider'],case,{},outputs,snapshot,snapshot['model_spec'])
        data['status']='completed'
    except Exception as exc:
        data['status']='failed';data['error']=type(exc).__name__+': '+str(exc)[:500]
    with sessions() as db:data['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
    write(path,data);print(json.dumps({'case':args.case,**data},ensure_ascii=False))


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--tag',default='acceptance-v4');p.add_argument('--case',required=True);p.add_argument('--repeat',type=int,default=1)
    asyncio.run(run(p.parse_args()))
