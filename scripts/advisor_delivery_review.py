"""Small, separately versioned remedial rehearsal. Never overwrite the lifecycle arm."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic
from beta.catalog_release import compile_catalog_release
from beta.providers import Provider
from scripts.advisor_transfer import GENERAL, WORK, build, read, proof
from scripts.advisor_transfer_trial import DIGEST, TAPES, runner, CAP, URL, FOLDER, TRIAL, write
from scripts.advisor_dialogue_nodes import run_node

EDITS = GENERAL.with_name('advisor-delivery-review-20261216.json')
OUT = WORK/'delivery'
CHECKS = [(1594,3),(1979,3),(1468,4),(870,5),(1658,2)]


def compile_review():
    snapshot=build()
    if snapshot['digest']!=DIGEST or not snapshot['trial_only'] or snapshot!=read(TRIAL/'candidate.json'):
        raise ValueError('Review trial inputs')
    patch=read(EDITS)
    graph=snapshot['catalog']
    cfg=snapshot['config']
    cfg['name']='顾问复核 · 行程、承接与组合答疑'
    route,=[e for e in graph['entities'] if e['id']==patch['product'] and e['status']=='approved']
    def fact(key):
        line,=[x for x in route['facts'] if x['key']==key and x['status']=='approved' and x['audience']=='customer']
        return line
    days=fact('route_outline')
    bound=fact('service_scope')
    if not all(patch[k] in days['value'] for k in ('itinerary','next_day')):
        raise ValueError('Review visit day and following day')
    bound['value']=patch['link']+bound['value']
    if len(bound['value'])>420:
        raise ValueError('Do not lose applicable conditions')
    bound['evidence'] += [v for v in days['evidence'] if v not in bound['evidence']]+[proof(EDITS,'link')]
    advice,=[r for r in graph['rules'] if r['id']=='tibet-sales-advisor']
    advice['value']=advice['value'].replace('怕累，挑實際移動或逐晚參考住宿說明。',patch['access'])
    if patch['access'] not in advice['value']:
        raise ValueError('Review consultation wording')
    advice['evidence'].append(proof(EDITS,'access'))
    method=cfg['scoped_methods']['sales_contact']
    method['instructions']=method['instructions'].replace(
        '報價後說謝謝、先看看，留意這次是否還有未提過的具體幫忙；別等人數和月份問齊。',patch['contact'])
    if patch['contact'] not in method['instructions']:
        raise ValueError('Review contact wording')
    method['evidence'].append(proof(EDITS,'contact'))
    cfg['skills']['reengagement']['instructions']=patch['follow']
    cfg['skills']['pricing']['instructions']=patch['pricing']+'\n'+cfg['skills']['pricing']['instructions']
    previous=os.environ.get('MODEL_PROFILES')
    try:
        os.environ['MODEL_PROFILES']=(TRIAL/'profiles.json').read_text('utf8')
        result=compile_catalog_release(cfg,graph,trial=True)
    finally:
        if previous is None:
            os.environ.pop('MODEL_PROFILES',None)
        else:
            os.environ['MODEL_PROFILES']=previous
    if (not result['trial_only'] or result['digest']==DIGEST or result['model_spec']!=snapshot['model_spec']
            or result['tool_contracts']!=snapshot['tool_contracts'] or result['config']['policy']!=cfg['policy']
            or result['catalog']['prices']!=graph['prices']):
        raise ValueError('Review the revised release')
    return result


def freeze():
    snap=compile_review()
    OUT.mkdir(exist_ok=False)
    write(OUT/'candidate.json',snap)
    files=[EDITS,Path(__file__).resolve(),OUT/'candidate.json']
    write(OUT/'source.json',dict(parent=DIGEST,digest=snap['digest'],
          hashes={p.name:sha256(p.read_bytes()).hexdigest() for p in files}))
    print(snap['digest'])


async def verify(indices):
    stage=runner()
    _,b=stage.authorize()
    stage.gate()
    if b['limit_cny']!=CAP:
        raise ValueError('No development clearance')
    snap=compile_review()
    manifest=read(OUT/'source.json')
    for p in [EDITS,Path(__file__).resolve(),OUT/'candidate.json']:
        if sha256(p.read_bytes()).hexdigest()!=manifest['hashes'][p.name]:
            raise ValueError('Review files changed')
    if snap!=read(OUT/'candidate.json') or snap['digest']!=manifest['digest']:
        raise ValueError('Candidate changed')
    for index in indices:
        cid,turn=CHECKS[index]
        if stage.spent()>CAP-0.65:
            print('Stop before reaching the cap')
            return
        folder=OUT/f'{cid}-{turn}'
        folder.mkdir(exist_ok=False)
        requests=[]
        def observe(body):
            if os.environ['DATABASE_URL']!=URL:
                raise ValueError('Invalid ledger')
            requests.append(stage.audit_request(body,snap))
            write(folder/f'wire-{len(requests)}.json',dict(body=body))
        before=stage.spent()
        start=monotonic()
        row=await run_node(TAPES[cid],turn,snap,lambda p:Provider(p,request_observer=observe))
        payload=dict(case=cid, turn=turn, variant='original',digest=snap['digest'],model='deepseek-flash',
            source_sha256=row['source_sha256'],row=row,requests=requests,cost_cny=stage.spent()-before,
            seconds=monotonic()-start)
        write(folder/'result.json',payload)
        print(cid,turn,row['job_status'],stage.spent(),flush=True)
        if row['job_status']!='completed':
            return


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=['freeze','verify'])
    parser.add_argument('indices',nargs='*',type=int)
    args=parser.parse_args()
    if any(i not in range(len(CHECKS)) for i in args.indices):
        parser.error('Unknown check')
    if args.action=='freeze':
        freeze()
    else:
        asyncio.run(verify(args.indices))
