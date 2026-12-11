"""Replay with invitation receipts separated from old reply prose."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-invitation-projection-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-timing-check-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211','advisor-contact-completion-20261211',
        'advisor-mandarin-options-trial-20261211','advisor-tip-terms-trial-20261211','advisor-timing-check-20261211')
    batch.ALLOCATION_CNY=1.7;batch.freeze()
    manifest=trial.read(OUT/'manifest.json')
    manifest['cases']=[c for c in manifest['cases'] if c['source_conversation_id']==1495]
    manifest.update(candidate='Same date-check configuration and facts; only system invitation projection keeps receipt metadata instead of duplicating the prior assistant message. Original conversation and audit receipts remain complete.',
        scope='One complete real five-turn development tape. Not held-out acceptance; same prompts/model as preceding candidate, independently generated replies. No default switch.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle'])
    p.add_argument('--turns',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;a.case=1495;a.arm='B';a.repeat=1;asyncio.run(replay.run(a))
