"""Same contact candidate, only the documented service-options data changes."""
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
from scripts.advisor_mandarin_options_20261211 import restore_mandarin_options
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-mandarin-options-trial-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL
    batch.SOURCE=ROOT/'private/advisor-contact-completion-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211','advisor-contact-completion-20261211')
    batch.ALLOCATION_CNY=2
    sections=trial.read(ROOT/'private/business-html-20261206/3-sections.json')
    def transform(graph):
        new,changes=restore_mandarin_options(graph,sections)
        trial.write(OUT/'source-review.json',changes)
        return new
    batch.freeze(catalog_transform=transform)
    manifest=trial.read(OUT/'manifest.json')
    real=next(c for c in manifest['cases'] if c['source_conversation_id']==1813)
    synthetic=deepcopy(real)
    synthetic.update(id='synthetic-mandarin-party-options',source_conversation_id=-912112,synthetic=True,
        origin='Developer-created English service option boundary, not a real customer',
        turns=['We are three adults looking at your ten-day Tibet route from Nyingchi. We want a Mandarin-speaking guide and our own private group. Can you explain the options?',
               'A fourth adult is joining us, so now there are four. We still want Mandarin and a private group. Can we choose our own dates, and does this confirm a departure or a price?'],
        turn_times=['2026-12-11T11:00:00+08:00','2026-12-11T11:02:00+08:00'],timeline=[],
        complete_source_timeline=False,source_completeness='synthetic',has_human_reply=False,
        semantic_replay_review='Three-person unknown is not rejection; four-person option is not booking or fare confirmation.')
    manifest.update(cases=[real,synthetic],candidate='Only add linked Mandarin guide service-options fact from supplied Dec6 HTML; same methods/model/runtime as completed contact candidate.',
        scope='Real #1813 full customer tape plus a separately labeled synthetic English count correction. No prior product data, fare or introduction restoration.')
    for p in (Path(__file__),ROOT/'scripts/advisor_mandarin_options_20261211.py'):
        manifest['files'][str(p.relative_to(ROOT))]=trial.hash_file(p)
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle'])
    p.add_argument('--case',type=int,choices=[1813,-912112]);p.add_argument('--turns',type=int,default=1)
    a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;a.arm='B';a.repeat=1
        asyncio.run(replay.run(a))
