"""Parallel examples for adjacent situations. Same reviewed clips, shared hard ceiling."""
import argparse
import asyncio
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text

from beta.catalog_release import compile_catalog_release
from beta.db import Record, factory
from beta.providers import Provider
from scripts.advisor_coaching_revision import first, FOLDER, freeze_candidate, proof, run_node
from scripts import advisor_coaching_revision as prior

HERE = Path(__file__).resolve()
SOURCE = HERE.parents[1]/'seed/advisor-decision-pairs.json'
TRIAL = FOLDER/'pairs'
NODES = FOLDER/'pairs-nodes'
REVIEW = FOLDER/'pairs-review.json'


def revise(parent):
    cfg = deepcopy(parent['config'])
    settings = first.read(SOURCE)
    cfg['modes']['sales']['goal'] = settings['goal']
    contact = cfg['scoped_methods']['sales_contact']
    contact['instructions'] = settings['contact']+'\n'+contact['instructions'].split('\n',1)[1]
    contact['evidence'].append(proof(SOURCE,'contact'))
    applied = set()
    for item in cfg['advisor_examples']:
        key = item['occasion']
        if item['mode']=='sales' and key in settings['cases']:
            item.update(settings['cases'][key])
            item['evidence'].append(proof(SOURCE,key))
            applied.add(key)
    if applied != settings['cases'].keys():
        raise ValueError('A contrast is unreachable')
    result = compile_catalog_release(cfg,parent['catalog'],trial=True)
    if (not parent['trial_only'] or any(result[k]!=parent[k] for k in
            ('model_spec','rules','catalog','tool_contracts'))):
        raise ValueError('Unexpected model, catalogue or tool change')
    return result


def prepare():
    parent,b = prior.authorize()
    files = [prior.node_path(n) for n in first.NODES]
    if (b['limit_cny']!=first.FIRST or TRIAL.exists() or NODES.exists()
            or any(first.read(p)['row']['job_status']!='completed' for p in files)):
        raise ValueError('Review initial stage')
    snap = revise(parent)
    manifest = first.read(prior.TRIAL/'manifest.json')
    first.freeze_rehearsal(FOLDER,TRIAL.name,manifest['cases'],snap,first.CAP,first.AUTH,first.TASK,
                           [SOURCE,HERE,prior.TRIAL/'manifest.json',*files])
    freeze_candidate(TRIAL/'candidate.json',snap)
    NODES.mkdir()


def verified():
    parent,b = prior.authorize()
    first.existing.trial.OUT = TRIAL
    manifest = first.existing.trial.verify()
    snap = revise(parent)
    if manifest['digest']!=snap['digest'] or snap!=first.read(TRIAL/'candidate.json'):
        raise ValueError('Frozen material drift')
    return snap,b


def file_for(key):
    return NODES/('{}-{}-{}.json'.format(*key))


async def calibrate(indices):
    snap,b = verified()
    if b['limit_cny']!=first.FIRST:
        raise ValueError('The calibration cap is closed')
    for index in indices:
        key = first.NODES[index]
        cid,turn,variant = key
        target = file_for(key)
        folder = FOLDER/'pairs-requests'/target.stem
        folder.mkdir(parents=True,exist_ok=False)
        audit = []

        def capture(body):
            audit.append(first.audit_request(body,snap))
            first.write(folder/f'{len(audit):03d}.json',dict(body=body))

        def provider(profile):
            if os.environ['DATABASE_URL']!=first.URL:
                raise ValueError('Wrong child ledger')
            return Provider(profile,request_observer=capture)

        start = first.spent()
        row = await run_node(first.TAPES[cid],turn,snap,provider,variant=variant)
        freeze_candidate(target,dict(case=cid,turn=turn,variant=variant,digest=snap['digest'],
            model='deepseek-flash',source_sha256=row['source_sha256'],row=row,requests=audit,
            cost_cny=first.spent()-start,seconds=row['metrics'].get('total_seconds')))
        print(target.stem,row['job_status'],row.get('error'),len(audit),row['new_invitations'],first.spent(),flush=True)
        if row['job_status']!='completed':
            break


def reviewed():
    snap,b = verified()
    review = first.read(REVIEW)
    if (review['digest']!=snap['digest'] or review['improved'] is not True or review['critical']
            or not review['evidence']):
        raise ValueError('Development review incomplete')
    for key in first.NODES:
        path = file_for(key)
        node = first.read(path)
        if (node['row']['job_status']!='completed' or node['digest']!=snap['digest']
                or first.sha256(path.read_bytes()).hexdigest()!=review['files'][path.name]
                or not node['requests'] or any(q['illustration'] and q['occasion'] in ('introduced','quoted','quote_only')
                    for q in node['requests'] if node['variant']!='original')):
            raise ValueError('Incomplete evidence or unsafe example')
    return b


def unlock():
    reviewed()
    with factory(first.URL)[1]() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        budget = db.get(Record,'model-budget')
        if budget.payload['limit_cny']!=first.FIRST or not budget.payload['approved']:
            raise ValueError('Unexpected budget')
        budget.payload = dict(budget.payload,limit_cny=first.CAP,
                              calibration_cny=budget.payload['reserved_cny'])
        db.commit()


def continuous(ids):
    if (reviewed()['limit_cny']!=first.CAP or not ids or not set(ids)<=first.TAPES.keys()
            or any((TRIAL/'D'/f'{i}-B-1.json').exists() for i in ids)):
        raise ValueError('Stage or existing output mismatch')
    first.existing.CAPS[2] = first.CAP
    args = SimpleNamespace(ids=list(map(str,ids)),stage=3,repeat=[1],version=TRIAL.name,observe_silence=True)
    asyncio.run(first.existing.execute(args,TRIAL,first.URL))


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','nodes','unlock','continuous'])
    parser.add_argument('indices',nargs='*',type=int)
    args = parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='nodes':
        asyncio.run(calibrate(args.indices))
    elif args.action=='unlock':
        unlock()
    else:
        continuous(args.indices)
