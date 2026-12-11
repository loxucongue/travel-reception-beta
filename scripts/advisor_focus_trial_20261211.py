"""Second immutable trial: add original-customer focus after first failed nodes."""
import argparse
import asyncio
import json
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial

PARENT=trial.OUT
OUT=PARENT/'focus-v2'


def freeze():
    if OUT.exists():raise ValueError('Preserve the frozen version')
    OUT.mkdir()
    manifest=trial.read(PARENT/'manifest.json')
    for name in ['catalog.json','profiles.json']:
        trial.write(OUT/name,trial.read(PARENT/name))
    for arm in 'ABCD':
        (OUT/arm).mkdir()
        for name in ['configuration.json','manifest.json']:
            trial.write(OUT/arm/name,trial.read(PARENT/arm/name))
    paths=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/advisor_trial_20261211.py',
        ROOT/'scripts/advisor_methods_20261211.py',ROOT/'scripts/causal_replay_20261209.py',
        OUT/'catalog.json',OUT/'profiles.json',*(OUT/a/'configuration.json' for a in 'ABCD')]
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in paths},
        parent=str(PARENT.relative_to(ROOT)),change='C/D also receive original-customer focus. A/B do not. Same catalogue and method candidate.',
        prior_gate='First two nodes did not support expansion; preserve those outputs and test focused customer evidence before other cases.')
    trial.write(OUT/'manifest.json',manifest)
    print('Frozen focus-v2; same parent ledger, no new reservation.')


async def lifecycle(args):
    from scripts import causal_replay_20261209 as replay
    trial.OUT=OUT;trial.verify()
    target=OUT/'lifecycles'/args.arm
    manifest=trial.read(OUT/'manifest.json'); arm=trial.read(OUT/args.arm/'manifest.json')
    if not target.exists():
        target.mkdir(parents=True)
        profiles=trial.read(OUT/'profiles.json')
        for p in profiles.values():p['cumulative_task_ceiling_cny']=28
        trial.write(target/'profiles.json',profiles)
        trial.write(target/'manifest.json',{**manifest,**arm,'files':manifest['files']})
    replay.OUT=target;replay.URL=trial.URL
    # The continuous candidate uses prepared context; no baseline injection.
    await replay.run(args)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node','lifecycle'])
    p.add_argument('--case',type=int);p.add_argument('--turn',type=int);p.add_argument('--turns',type=int,default=1)
    p.add_argument('--arm',choices=list('ABCD'),default='D');p.add_argument('--repeat',type=int,default=1)
    args=p.parse_args()
    if args.action=='freeze':freeze()
    elif args.action=='node':
        trial.OUT=OUT;asyncio.run(trial.node(args))
    else:
        if args.arm!='D':raise ValueError('Lifecycle candidate must be chosen explicitly; current D only')
        asyncio.run(lifecycle(args))
