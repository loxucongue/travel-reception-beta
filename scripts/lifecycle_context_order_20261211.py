"""Controlled prompt-layout experiment; no facts, methods or permissions added."""
import argparse,asyncio,hashlib,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.lifecycle_calibration_20261211 import BATCH,URL,read,write,replay,acceptance
import beta.catalog_runtime as runtime
from beta.catalog_release import compile_catalog_release
from beta.db import factory,put
METHOD='\nActive configured methods ('
CONTEXT='\nRuntime context ('
TAIL='\nReply in the language of the guest current sentence or explicit request.'

def reordered(text):
    prefix,methods=text.split(METHOD,1)
    methods,context=methods.split(CONTEXT,1)
    context,tail=context.rsplit(TAIL,1)
    return prefix+CONTEXT+context+METHOD+methods+TAIL+tail

def install():
    original=runtime.system_text
    runtime.system_text=lambda *a,**kw:reordered(original(*a,**kw))

def freeze():
    source=BATCH/'candidate-v3';target=BATCH/'candidate-v3-layout'
    if target.exists():raise ValueError('Existing frozen experiment')
    target.mkdir()
    for file in ['configuration.json','catalog.json','profiles.json']:write(target/file,read(source/file))
    replay.OUT=target;replay.URL=URL;replay.configure()
    snap=compile_catalog_release(read(target/'configuration.json'),read(target/'catalog.json'),trial=True)
    with factory(URL)[1]() as db:r=put(db,'release',snap,owner='layout-experiment');db.commit();rid=r.id
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',target/'configuration.json',target/'catalog.json',target/'profiles.json',ROOT/'private/lifecycle-20261211/selected-reviewed.json']
    write(target/'manifest.json',{**read(source/'manifest.json'),'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],
      'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in files},'parent_candidate':'candidate-v3','change':'Exact same system segments; active methods after runtime data. Test adapter only, no default runtime change.'})
    print(rid)

async def run(a):
    install();replay.OUT=BATCH/'candidate-v3-layout';replay.URL=URL;a.arm='B';a.repeat=1
    await replay.run(a)

async def terminal(a):
    install();acceptance.OUT=BATCH;acceptance.URL=URL;a.tag='candidate-v3-layout';a.repeat=1
    await acceptance.terminal(a)

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','terminal']);p.add_argument('--case',type=int);p.add_argument('--turns',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze()
    else:asyncio.run(run(a) if a.action=='run' else terminal(a))
