"""Isolated accepted-contact handoff and explicit keep-chatting counterexample."""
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
from scripts.advisor_contact_completion_20261211 import contact_completion
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-contact-completion-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211')
    batch.ALLOCATION_CNY=3
    batch.freeze(configuration_transform=contact_completion)
    manifest=trial.read(OUT/'manifest.json')
    source=ROOT/'private/advisor-history-20261211/lifecycles/manifest.json'
    real=deepcopy(next(c for c in trial.read(source)['cases'] if c['source_conversation_id']==1813))
    synthetic=deepcopy(real)
    synthetic.update(id='synthetic-contact-for-later',source_conversation_id=-912111,synthetic=True,
        origin='Developer-created refusal-to-transfer counterexample, not a real customer',
        turns=['We are four adults interested in a private Tibet trip with a Mandarin-speaking guide. Could you explain the options?',
            'My LINE ID is testguest912111, but only keep it for later. I want to continue talking with the AI here. Please do not transfer me to an advisor yet.'],
        turn_times=['2026-12-11T10:00:00+08:00','2026-12-11T10:02:00+08:00'],
        timeline=[],complete_source_timeline=False,source_completeness='synthetic',
        semantic_replay_review='Explicit consent boundary counterexample',has_human_reply=False)
    manifest.update(cases=[real,synthetic],candidate='Replace only contact method to complete agreed advisor continuation. No new tool, intent router, source facts or price change.',
        scope='Real #1813 tape with repeats and separately labeled synthetic English consent counterexample. Review actual contact/handoff records, replies, and post-handoff cancellation; no real sending or default switch.')
    for p in (Path(__file__),ROOT/'scripts/advisor_contact_completion_20261211.py'):
        manifest['files'][str(p.relative_to(ROOT))]=trial.hash_file(p)
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle']);p.add_argument('--case',type=int,choices=[1813,-912111]);p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;a.arm='B'
        asyncio.run(replay.run(a))
