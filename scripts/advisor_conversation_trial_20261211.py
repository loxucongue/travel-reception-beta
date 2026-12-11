"""Change one configured consultation method; use existing bounded trial funds."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts.advisor_conversation_methods_20261211 import conversation_methods
from beta.catalog_release import compile_catalog_release
from beta.db import Record, put

PARENT=ROOT/'private/advisor-history-20261211'
OUT=PARENT/'conversation-v2'
URL='sqlite:///'+(PARENT/'replays.db').as_posix()


def freeze():
    if OUT.exists():raise ValueError('Keep frozen prior results')
    trial.OUT=PARENT;trial.URL=URL;sessions=trial.configure(12)
    with sessions() as db:
        b=db.get(Record,'model-budget').payload
        if not b['approved'] or b['limit_cny']!=12:raise ValueError('Expected existing bounded allocation')
    OUT.mkdir();(OUT/'D').mkdir()
    graph=trial.read(PARENT/'catalog.json')
    cfg=conversation_methods(trial.read(PARENT/'C/configuration.json'))
    trial.write(OUT/'catalog.json',graph);trial.write(OUT/'profiles.json',trial.read(PARENT/'profiles.json'))
    trial.write(OUT/'D/configuration.json',cfg)
    snap=compile_catalog_release(cfg,graph,trial=True)
    with sessions() as db:r=put(db,'release',snap,owner='conversation-method');db.commit();rid=r.id
    trial.write(OUT/'D/manifest.json',{'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec'],'arm':'D'})
    manifest=trial.read(PARENT/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/advisor_conversation_methods_20261211.py',
        ROOT/'scripts/advisor_trial_20261211.py',OUT/'catalog.json',OUT/'profiles.json',OUT/'D/configuration.json']
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        experiment='One consultation skill replaced. Original chat roles, same facts, context, other skills and Flash settings. No added allocation.')
    trial.write(OUT/'manifest.json',manifest)
    print('Frozen consultation method replacement; no new allocation')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node']);p.add_argument('--case',type=int);p.add_argument('--turn',type=int)
    p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        trial.OUT=OUT;trial.URL=URL;args.arm='D';asyncio.run(trial.node(args))
