"""Fill untested v8 consultation paths; do not rerun known date failures."""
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

OUT=ROOT/'private/advisor-breadth-v8-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
CASES={1813:'Private request then volunteered contact; do not invent missing product or external assignment.',
    1535:'Flexible timing, price and gratuities; distinguish scope and unknown amounts.',
    1468:'Undecided January timing and later refusal to add contact; respect source chronology and stop pushing.',
    1594:'Older companion with limited walking; describe sourced features without certifying health or accessibility.'}


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211','advisor-direct-evidence-20261211')
    batch.ALLOCATION_CNY=4
    batch.freeze()
    source=ROOT/'private/advisor-history-20261211/lifecycles/manifest.json'
    manifest=trial.read(OUT/'manifest.json')
    manifest.update(cases=[deepcopy(c) for c in trial.read(source)['cases'] if c['source_conversation_id'] in CASES],
        candidate='Same baseline advisor methods and latest-source facts with TripNeeds v2. Four previously untested lifecycle paths on this candidate; known #1495/#1674 failures remain failed and are not rerun.',
        review_scope=CASES,source_manifest_sha256=trial.hash_file(source),
        acceptance_scope='New branch with real customer-only original tape; customer follow-ups were historical, not reactions to this candidate. Assess branch mismatch before each continuation. Missing attachments do not become evidence. No default switch or real sending.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle']);p.add_argument('--case',type=int,choices=list(CASES));p.add_argument('--turns',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    elif args.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B';args.repeat=1
        asyncio.run(replay.run(args))
