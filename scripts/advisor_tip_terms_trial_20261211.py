"""Product-bound tip terms: real Chinese tape and English private-tour counterexample."""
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
from scripts.advisor_tip_terms_20261211 import structure_tip_terms
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-tip-terms-trial-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=ROOT/'private/advisor-contact-completion-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211','advisor-contact-completion-20261211',
        'advisor-mandarin-options-trial-20261211')
    batch.ALLOCATION_CNY=2.8
    sections=trial.read(ROOT/'private/business-html-20261206/3-sections.json')
    def transform(graph):
        new,review=structure_tip_terms(graph,sections)
        trial.write(OUT/'source-review.json',review)
        return new
    batch.freeze(catalog_transform=transform)
    manifest=trial.read(OUT/'manifest.json')
    source=trial.read(ROOT/'private/advisor-history-20261211/lifecycles/manifest.json')
    real=deepcopy(next(c for c in source['cases'] if c['source_conversation_id']==1535))
    synthetic=deepcopy(real)
    synthetic.update(id='synthetic-english-private-tips',source_conversation_id=-912113,synthetic=True,
        origin='Developer-created private-tour fee boundary, not a real customer',
        turns=['For your E10 private Tibet tour with an English-speaking guide, are tips included or compulsory? What is the suggested per-person daily amount for the guide and driver? I only need that explanation, not a total price.'],
        turn_times=['2026-12-11T12:00:00+08:00'],timeline=[],complete_source_timeline=False,
        source_completeness='synthetic',has_human_reply=False,
        semantic_replay_review='The new product terms must remain usable for the documented private service, not disappear from all replies.')
    manifest.update(cases=[real,synthetic],candidate='Only relocate private tips into product financial_terms and turn general FAQ into a sourced index. Same contact methods/runtime; not using the separate Mandarin-options data candidate.',
        scope='Real #1535 Chinese shared-tour tape and separate synthetic English private-tour question. No Chinese tip policy inferred, no legacy source or prices restored.')
    for p in (Path(__file__),ROOT/'scripts/advisor_tip_terms_20261211.py'):
        manifest['files'][str(p.relative_to(ROOT))]=trial.hash_file(p)
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle'])
    p.add_argument('--case',type=int,choices=[1535,-912113]);p.add_argument('--turns',type=int,default=1)
    p.add_argument('--repeat',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;a.arm='B';asyncio.run(replay.run(a))
