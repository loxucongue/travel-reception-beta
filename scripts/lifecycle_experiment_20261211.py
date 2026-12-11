"""Freeze explicit model/method contrasts without rewriting earlier evidence."""
import argparse,asyncio,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.lifecycle_calibration_20261211 import BATCH,URL,read,write,replay,acceptance
from beta.catalog_release import compile_catalog_release
from beta.db import put,factory

def freeze(a):
    source=BATCH/a.source;target=BATCH/a.tag
    if target.exists():raise ValueError('Existing frozen candidate')
    cfg=read(source/'configuration.json');graph=read(source/'catalog.json');manifest=read(source/'manifest.json')
    profiles=read(source/'profiles.json')
    if a.effort:profiles['flash_quality']['reasoning_effort']=a.effort
    target.mkdir();write(target/'configuration.json',cfg);write(target/'catalog.json',graph);write(target/'profiles.json',profiles)
    replay.OUT=target;replay.URL=URL;replay.configure()
    snap=compile_catalog_release(cfg,graph,trial=True)
    with factory(URL)[1]() as db:r=put(db,'release',snap,owner=a.tag);db.commit();rid=r.id
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',target/'configuration.json',target/'catalog.json',target/'profiles.json',ROOT/'private/lifecycle-20261211/selected-reviewed.json']
    write(target/'manifest.json',{**manifest,'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],
      'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},'parent_candidate':a.source,'change':{'reasoning_effort':a.effort}})
    print({'tag':a.tag,'release':rid,'effort':a.effort})

async def run(a):
    replay.OUT=BATCH/a.tag;replay.URL=URL;a.arm='B';a.repeat=1
    await replay.run(a)

async def terminal(a):
    acceptance.OUT=BATCH;acceptance.URL=URL;a.repeat=1
    await acceptance.terminal(a)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','terminal']);p.add_argument('--source',default='candidate-v2');p.add_argument('--tag',required=True);p.add_argument('--effort',choices=['low','high']);p.add_argument('--case',type=int);p.add_argument('--turns',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze(a)
    else:asyncio.run(run(a) if a.action=='run' else terminal(a))
