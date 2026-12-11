"""Continuous real customer tapes; never insert old assistant answers."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay

PARENT=ROOT/'private/advisor-history-20261211'
SOURCE=PARENT/'ordered-v3'
OUT=PARENT/'lifecycles'
URL='sqlite:///'+(PARENT/'replays.db').as_posix()


def freeze():
    if OUT.exists():raise ValueError('Preserve frozen lifecycle results')
    OUT.mkdir()
    arm=trial.read(SOURCE/'C/manifest.json');manifest=trial.read(SOURCE/'manifest.json')
    trial.write(OUT/'profiles.json',trial.read(PARENT/'profiles.json'))
    trial.write(OUT/'configuration.json',trial.read(SOURCE/'C/configuration.json'))
    trial.write(OUT/'catalog.json',trial.read(SOURCE/'catalog.json'))
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',
        OUT/'catalog.json',OUT/'configuration.json',OUT/'profiles.json']
    manifest.update(release_id=arm['release_id'],digest=arm['digest'],model_spec=arm['model_spec'],
        files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        scope='Continuous replay of real customer text, new assistant replies and persisted state. No historical assistant text is inserted. Branch references must be reviewed between steps. Not evidence of real customer reactions or conversion.',
        candidate='Original advisor method, not the unproven conversation-v2 replacement',
        budget='Shared existing history trial allocation, hard cap CNY12; no new funds')
    trial.write(OUT/'manifest.json',manifest)
    print('Frozen continuous lifecycle candidate within existing budget')


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
