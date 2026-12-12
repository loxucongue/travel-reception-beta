"""Paired Flash nodes and isolated customer tapes. Run via python -m scripts.chat_quality_20261212."""
import argparse
import asyncio
import json
import os
from pathlib import Path
from copy import deepcopy
from types import SimpleNamespace

from beta.budget import reserve
from beta.catalog_release import compile_catalog_release
from beta.db import Base, Record, factory, put
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.rehearsal_environment import environment
from scripts.settle_lifecycle_20261211 import settle

ROOT = Path(__file__).resolve().parents[1]
PRIVATE = ROOT / 'private'
OUT = PRIVATE / 'chat-quality-20261212'
SOURCE = PRIVATE / 'advisor-boundaries-20261212/review/D'
CATALOG = PRIVATE / 'advisor-repair-20261212/priced-candidate/catalog.json'
AUTH = PRIVATE / 'chat-quality-budget-20261212.json'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()
NODES = [(1495,4),(1674,6),(870,3),(870,4),(870,5),(1535,3),(1276,2),(1908,3)]
LIVES = [870,1495,1908,1813,1535,742,959,1658,1501,379,1468,1276]
HOLD = [326,613,626,628,752,947,1076,1161,1185,2006]


def initialize():
    if OUT.exists():
        raise ValueError('Do not allocate twice')
    auth = trial.read(AUTH)
    cap = auth['task_cap_cny']
    master = environment()
    with master() as db:
        budget = db.get(Record,'model-budget').payload
    if (cap!=50 or auth not in budget['authorizations'] or
            budget['reserved_cny'] != auth['spent_at_start']):
        raise ValueError('Reconcile master grant before proceeding')
    previous=trial.read(SOURCE/'manifest.json')
    for p in [SOURCE/'configuration.json',SOURCE/'profiles.json',CATALOG]:
        if trial.hash_file(p)!=previous['files'][str(p.relative_to(ROOT))]:
            raise ValueError('Reviewed inputs changed')
    cases=[c for c in trial.read(CATALOG.parent/'manifest.json')['cases']
           if c['source_conversation_id'] in set(LIVES+[i for i,t in NODES])]
    for c in cases:
        if c['privacy_review']!='reviewed':
            raise ValueError('Unreviewed tape')
    for i,t in NODES:
        c=next(c for c in cases if c['source_conversation_id']==i)
        prior,_=trial.historical_prefix(c,c['turn_times'][t-1],c['turns'][t-1])
        if not prior or 'mention://' in str(prior):
            raise ValueError('Check historical prefix')
    # These exact customer-only texts were read and reviewed locally. Never send
    # the timeline of these new cases, personal identifiers or internal notes.
    for c in trial.read(PRIVATE/'lifecycle-20261211/population-private.json')['cases']:
        if c['source_conversation_id'] not in HOLD:
            continue
        if c['previously_exercised'] or c['incoming_attachment_count'] or c['has_human_reply']:
            raise ValueError('Invalid holdout')
        cases.append({**{k:c[k] for k in ('id','source_conversation_id','turns','turn_times')},
                      'privacy_review':'customer_text_reviewed','mode':'sales','held_out':True})
    if {c['source_conversation_id'] for c in cases}!=set(LIVES+HOLD+[i for i,t in NODES]):
        raise ValueError('Source set incomplete')
    profiles=trial.read(SOURCE/'profiles.json')
    for profile in profiles.values():
        if profile['model']!='deepseek-flash':
            raise ValueError('Only Flash permitted')
        profile['cumulative_task_ceiling_cny']=cap
    OUT.mkdir()
    reservation=reserve({'model':'deepseek-flash-chat-allocation',
                         'cumulative_task_ceiling_cny':auth['spent_at_start']+cap}, cap)
    allocation={'authorization':AUTH.name,'master_reservation_id':reservation,'amount_cny':cap,
                'master_start_cny':auth['spent_at_start'],'scope':auth['scope']}
    trial.write(OUT/'allocation.json',allocation)
    engine,sessions=factory(URL)
    Base.metadata.create_all(engine)
    with sessions() as db:
        put(db,'budget',{'approved':True,'reserved_cny':0,'limit_cny':cap,
                         'authorizations':[allocation]},id='model-budget')
        db.commit()
    trial.write(OUT/'profiles.json',profiles)
    trial.write(OUT/'cases.json',cases)
    trial.write(OUT/'inputs.json',{str(p.relative_to(ROOT)):trial.hash_file(p) for p in
        [OUT/'profiles.json',OUT/'cases.json',CATALOG,SOURCE/'configuration.json',AUTH]})
    print('Allocated once. Eligible tapes',len(cases))


def link_intake_guidance(catalog):
    """Trial data migration only. Same supplier, document and destination."""
    graph=deepcopy(catalog)
    entities={e['id']:e for e in graph['entities']}
    source=entities['tibet-service']
    age=next(f for f in source['facts'] if f['key']=='age')
    evidence=age['evidence']
    if (age['status']!='approved' or age['audience']!='customer' or
            not evidence or not evidence[0].get('sha256') or evidence[0]['pointer']!='4-s4'):
        raise ValueError('Recheck the age and credential source')
    for code in ['a10','b8','l8','p11','p9','w8']:
        route=entities['au-cn-'+code]
        if (route['supplier_id']!=source['supplier_id'] or route['destination_ids']!=source['destination_ids']
                or route['evidence'][0]['sha256']!=evidence[0]['sha256']
                or route['evidence'][0]['pointer']!='4-s3'
                or any(f['key']=='age' for f in route['facts'])):
            raise ValueError('Verify route linkage before using supplemental intake guidance')
        route['shared_fact_refs'].append({'entity_id':source['id'],'fact_ids':[age['id']],
             'evidence':[route['evidence'][0],evidence[0]],'status':'approved'})
    return graph


def freeze(folder):
    arm='D' if folder.name!='before' else 'C'
    for p,d in trial.read(OUT/'inputs.json').items():
        if trial.hash_file(ROOT/p)!=d:
            raise ValueError('Changed input')
    environment()
    os.environ['MODEL_PROFILES']=(OUT/'profiles.json').read_text('utf8')
    cfg=trial.read(SOURCE/'configuration.json')
    if arm=='D':
        from beta.chat_quality import chat_candidate
        cfg=chat_candidate(cfg)
    graph=trial.read(CATALOG)
    if folder.name in ('second','final','focused','charges','basis','card'):
        graph=link_intake_guidance(graph)
    snap=compile_catalog_release(cfg,graph,trial=True)
    if snap['model_spec']!=trial.read(SOURCE/'manifest.json')['model_spec']:
        raise ValueError('Model mismatch')
    folder.mkdir()
    target=folder/arm
    target.mkdir()
    with factory(URL)[1]() as db:
        row=put(db,'release',snap,owner='chat-'+folder.name)
        db.flush()
        release_id=row.id
        db.commit()
    trial.write(target/'configuration.json',cfg)
    trial.write(target/'catalog.json',graph)
    for dest in [folder,target]:
        (dest/'profiles.json').write_bytes((OUT/'profiles.json').read_bytes())
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),Path(trial.__file__),Path(replay.__file__),
           ROOT/'scripts/replay_integrity.py',target/'configuration.json',folder/'profiles.json',target/'profiles.json',
           CATALOG,target/'catalog.json',OUT/'cases.json']
    manifest={'cases':trial.read(OUT/'cases.json'),'nodes':NODES,'held_out':HOLD,
              'arm':arm,'release_id':release_id,'digest':snap['digest'],'model_spec':snap['model_spec'],
              'files':{str(p.relative_to(ROOT)):trial.hash_file(p) for p in files}}
    for dest in [folder,target]:
        trial.write(dest/'manifest.json',manifest)
    for f in files:
        if not f.is_relative_to(PRIVATE):
            path=folder/'frozen-source'/f.relative_to(ROOT)
            path.parent.mkdir(exist_ok=True,parents=True)
            path.write_bytes(f.read_bytes())
    print(folder.name,snap['digest'])


async def execute(folder,args):
    trial.OUT,trial.URL=folder,URL
    manifest=trial.verify()
    arm=manifest['arm']
    replay.OUT,replay.URL=folder/arm,URL
    semaphore=asyncio.Semaphore(2)
    async def run(case,turn):
        async with semaphore:
            if turn:
                await trial.node(SimpleNamespace(case=case,turn=turn,arm=arm,repeat=args.repeat))
            else:
                await replay.run(SimpleNamespace(case=case,turns=100,arm='B',repeat=args.repeat))
    if args.action=='nodes':
        batch=[(c,t) for c,t in NODES if not args.ids or c in args.ids]
    else:
        allowed=HOLD if args.action=='hold' else LIVES
        if not args.ids or len(set(args.ids))!=len(args.ids) or not set(args.ids)<=set(allowed):
            raise ValueError('Choose distinct cases from this phase')
        batch=[(c,None) for c in args.ids]
    await asyncio.gather(*(run(c,t) for c,t in batch))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['initialize','freeze','nodes','lives','hold','settle'])
    parser.add_argument('version',choices=['before','first','second','final','focused','charges','basis','card'],default='before',nargs='?')
    parser.add_argument('ids',nargs='*',type=int)
    parser.add_argument('--repeat',type=int,default=1)
    args=parser.parse_args()
    if (OUT/'settlement.json').exists():
        raise ValueError('Ledger closed')
    if args.action=='initialize':
        initialize()
    elif args.action=='freeze':
        freeze(OUT/args.version)
    elif args.action=='settle':
        print(settle(OUT,PRIVATE/'real-acceptance.db'))
    else:
        asyncio.run(execute(OUT/args.version,args))
