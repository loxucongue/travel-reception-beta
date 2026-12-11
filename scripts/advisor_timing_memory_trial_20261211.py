"""Independent timing claims, original advisor configuration and real tapes."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-timing-memory-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL
    # Keep the baseline method; do not silently adopt either rejected style or
    # planning-example candidate. Only new-schema memory/tool behavior changes.
    batch.SOURCE=ROOT/'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211')
    batch.ALLOCATION_CNY=4
    batch.freeze()
    manifest=trial.read(OUT/'manifest.json')
    source=ROOT/'private/advisor-history-20261211/lifecycles/manifest.json'
    manifest.update(cases=[deepcopy(c) for c in trial.read(source)['cases'] if c['source_conversation_id'] in (1495,1674)],
        candidate='Independent dates by event/place/topic via the existing update_trip tool. New TripNeeds v2 in a fresh isolated database; no old trials migrated. Baseline advisor methods, facts and Flash settings unchanged.',
        source_manifest=str(source.relative_to(ROOT)),source_manifest_sha256=trial.hash_file(source),
        review_gate='Review customer corrections, multi-city dates, latest return bound and unverified train duration from full replies, source claims and tools. Source branches and unrun turns remain explicit. No real sending or default switch.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['freeze','run','settle'])
    parser.add_argument('--case',type=int);parser.add_argument('--turns',type=int,default=1);args=parser.parse_args()
    if args.action=='freeze':freeze()
    elif args.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
