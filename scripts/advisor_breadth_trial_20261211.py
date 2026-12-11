"""Broaden graded consultation review without adopting the rejected gap prompt."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from beta.db import factory, Record

PARENT=ROOT/'private/advisor-timing-20261211'
OUT=PARENT/'breadth'
URL='sqlite:///'+(PARENT/'replays.db').as_posix()


def freeze():
    if OUT.exists():raise ValueError('Preserve previous evidence')
    with factory(URL)[1]() as db:
        b=db.get(Record,'model-budget').payload
        if not b['approved'] or b['limit_cny']!=4:raise ValueError('Existing four-yuan batch must remain open')
        print(trial.json.dumps({'spent_and_reserved_cny':b['reserved_cny'],'limit_cny':b['limit_cny']}))
    OUT.mkdir()
    for filename in ('profiles.json','configuration.json','catalog.json'):
        trial.write(OUT/filename,trial.read(PARENT/filename))
    manifest=trial.read(PARENT/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/causal_replay_20261209.py',
        OUT/'profiles.json',OUT/'configuration.json',OUT/'catalog.json']
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        candidate='Existing runtime and original advisor methods. Diagnostic gap text NOT adopted. Review unrelated cases before inferring general performance from a recurring single-case failure.',
        cases=[c for c in manifest['cases'] if c['source_conversation_id'] in (1658,1594,1908)],
        budget='Shared existing CNY4 timing allocation, including diagnostic costs; no additional funds',
        review_gate='Keep date misinterpretation as clearly affects consultation. Measure other case outcomes separately; critical price/entitlement/commitment/privacy/refusal violations remain unacceptable. Do not manufacture a percentage from these three cases.')
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
