"""Compare sourced FAQ applicability without adopting rejected pacing guidance."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_source_scope_20261211 import qualify_english_faq

OUT=ROOT/'private/advisor-scoped-faq-trial-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def freeze():
    source=ROOT/'private/advisor-offering-20261211'
    stage=ROOT/'private/advisor-scoped-faq-input-20261211'
    if stage.exists() or OUT.exists():raise ValueError('Preserve prior evidence')
    graph,changes=qualify_english_faq(trial.read(source/'catalog.json'),
        trial.read(ROOT/'private/business-html-20261206/3-sections.json'))
    stage.mkdir()
    for name in ('configuration.json','profiles.json','manifest.json'):trial.write(stage/name,trial.read(source/name))
    trial.write(stage/'catalog.json',graph)
    batch.OUT=OUT;batch.URL=URL;batch.SOURCE=stage
    batch.PRIOR_BATCHES=(*batch.PRIOR_BATCHES,'advisor-receipts-20261211','advisor-calendar-20261211',
        'advisor-timing-20261211','advisor-contact-method-20261211','advisor-offering-20261211','advisor-pacing-20261211')
    batch.ALLOCATION_CNY=2.5
    batch.freeze()
    manifest=trial.read(OUT/'manifest.json')
    cases=trial.read(ROOT/'private/advisor-timing-20261211/manifest.json')['cases']
    manifest.update(cases=[next(c for c in cases if c['source_conversation_id']==1594),
        next(c for c in manifest['cases'] if c['source_conversation_id']==35)],
        candidate='FAQ source-service qualification only. Original offering/configuration unchanged; pacing experiment was not adopted. No prices, old product data or runtime changes.',
        review_gate='Two complete mobility tapes and explicit-private-group counterexample. Read actual claims and applicable evidence; the contextual qualifier does not prohibit discussing an alternative private tour. No automatic grade.')
    for path in (Path(__file__),ROOT/'scripts/advisor_source_scope_20261211.py'):
        manifest['files'][str(path.relative_to(ROOT))]=trial.hash_file(path)
    trial.write(OUT/'manifest.json',manifest)
    trial.write(OUT/'source-review.json',changes)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run']);p.add_argument('--case',type=int)
    p.add_argument('--turns',type=int,default=1);p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:
        replay.OUT=OUT;replay.URL=URL;args.arm='B'
        asyncio.run(replay.run(args))
