"""Same source/model/methods; remove holiday implications from departure queries."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay

OUT=ROOT/'private/advisor-calendar-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-receipts-20261211'
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211')
    batch.freeze()
    manifest=trial.read(OUT/'manifest.json')
    manifest['candidate']='Only reference_departures result semantics change: departure-window query no longer reports holiday-fit or spare-days derivatives. Same source catalogue, advisor methods, Flash settings and customer tape as receipts trial.'
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
