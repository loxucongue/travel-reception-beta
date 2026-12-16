"""Second calibration with the same ledger, frozen inputs and tool contracts."""
import argparse
import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from sqlalchemy import text

from beta.catalog_release import compile_catalog_release
from beta.db import factory, Record
from beta.providers import Provider
from scripts import advisor_coaching_trial as first
from scripts.advisor_dialogue_nodes import run_node
from scripts.tibet_advisor_20261216 import proof, freeze_candidate

FOLDER=first.FOLDER
TRIAL=FOLDER/'revised'
NODES=FOLDER/'revised-nodes'
GUIDE=Path(__file__).resolve().parents[1]/'seed/advisor-sales.zh.md'


def revise(parent):
    if parent['digest'] != first.DIGEST or not parent['trial_only']:
        raise ValueError('Review baseline')
    cfg=deepcopy(parent['config'])
    style,consultation,contact=(part.split('\n',1)[1].strip()
                                for part in GUIDE.read_text('utf8').split('\n## ')[1:])
    cfg['modes']['sales'].update(
        response_style=style,goal='聽懂客人這一句。解答問題，讓選擇容易一點。有獲得聯繫的好時機就自然邀請一次。')
    for key,prose,marker in [('sales_contact',contact,'For a message with a voluntary invitation'),
                             ('sales_consultation',consultation,'依 introduction')]:
        skill=cfg['scoped_methods'][key]
        if skill['service_modes']!=['sales'] or skill['instructions'].count(marker)!=1:
            raise ValueError('Review skill source')
        skill['instructions']=prose+'\n'+skill['instructions'][skill['instructions'].index(marker):]
        skill['evidence'].append(proof(GUIDE,key))
    snap=compile_catalog_release(cfg,parent['catalog'],trial=True)
    if any(snap[k]!=parent[k] for k in ('model_spec','rules','catalog','tool_contracts')):
        raise ValueError('Unexpected catalogue or tool change')
    return snap


def prepare():
    parent,b=first.authorize()
    if b['limit_cny']!=first.FIRST or TRIAL.exists() or NODES.exists():
        raise ValueError('Review calibration')
    files=[first.node_path(*node) for node in first.NODES]
    if any(first.read(f)['row']['job_status']!='completed' for f in files):
        raise ValueError('Review incomplete nodes before branching')
    snap=revise(parent)
    old=first.read(first.TRIAL/'manifest.json')
    first.freeze_rehearsal(FOLDER,'revised',old['cases'],snap,first.CAP,first.AUTH,first.TASK,
                           [GUIDE,Path(__file__).resolve(),first.TRIAL/'manifest.json',*files])
    freeze_candidate(TRIAL/'candidate.json',snap)
    NODES.mkdir()


def authorize():
    parent,b=first.authorize()
    first.existing.trial.OUT=TRIAL
    frozen=first.existing.trial.verify()
    snap=revise(parent)
    if snap!=first.read(TRIAL/'candidate.json') or frozen['digest']!=snap['digest']:
        raise ValueError('Rehearsal changed')
    return snap,b


def node_path(key):
    return NODES/('{}-{}-{}.json'.format(*key))


async def nodes(indices):
    snap,b=authorize()
    if b['limit_cny']!=first.FIRST:
        raise ValueError('Calibration closed')
    for idx in indices:
        key=first.NODES[idx]
        cid,turn,variant=key
        file=node_path(key)
        folder=FOLDER/'revised-requests'/file.stem
        folder.mkdir(parents=True,exist_ok=False)
        requests=[]

        def observe(body):
            requests.append(first.audit_request(body,snap))
            first.write(folder/f'{len(requests):03d}.json',dict(body=body))

        def provider(profile):
            if os.environ['DATABASE_URL']!=first.URL:
                raise ValueError('Wrong ledger')
            return Provider(profile,request_observer=observe)

        before=first.spent()
        started=monotonic()
        row=await run_node(first.TAPES[cid],turn,snap,provider,variant=variant)
        freeze_candidate(file,dict(case=cid,turn=turn,variant=variant,digest=snap['digest'],model='deepseek-flash',
                        source_sha256=row['source_sha256'],row=row,requests=requests,cost_cny=first.spent()-before,
                        seconds=monotonic()-started))
        print(file.stem,row['job_status'],row.get('error'),len(requests),row['new_invitations'],first.spent(),flush=True)
        if row['job_status']!='completed':
            break


def gate(snap):
    review=first.read(FOLDER/'revised-review.json')
    if (review['digest']!=snap['digest'] or review['improved'] is not True or review['critical']
            or not review['evidence']):
        raise ValueError('Review did not authorize expansion')
    for key in first.NODES:
        file=node_path(key)
        item=first.read(file)
        if (item['row']['job_status']!='completed' or item['digest']!=snap['digest']
                or first.sha256(file.read_bytes()).hexdigest()!=review['files'][file.name]):
            raise ValueError('Incomplete or changed calibration')


def unlock():
    snap,_=authorize()
    gate(snap)
    with factory(first.URL)[1]() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        rec=db.get(Record,'model-budget')
        if rec.payload['limit_cny']!=first.FIRST or not rec.payload['approved']:
            raise ValueError('Unexpected budget')
        rec.payload=dict(rec.payload,limit_cny=first.CAP,calibration_cny=rec.payload['reserved_cny'])
        db.commit()


def continuous(ids):
    snap,b=authorize()
    gate(snap)
    if (b['limit_cny']!=first.CAP or not ids or not set(ids)<=first.TAPES.keys()
            or any((TRIAL/'D'/f'{i}-B-1.json').exists() for i in ids)):
        raise ValueError('Review previous output')
    first.existing.CAPS[2]=first.CAP
    options=SimpleNamespace(ids=list(map(str,ids)),stage=3,repeat=[1],version='revised',observe_silence=True)
    asyncio.run(first.existing.execute(options,TRIAL,first.URL))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','nodes','unlock','continuous'])
    parser.add_argument('indices',nargs='*',type=int)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='nodes':
        asyncio.run(nodes(args.indices))
    elif args.action=='unlock':
        unlock()
    else:
        continuous(args.indices)
