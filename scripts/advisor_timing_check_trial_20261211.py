"""One new generic calendar capability; same date-test source and model."""
import argparse
import asyncio
from copy import deepcopy
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.settle_lifecycle_20261211 import settle

OUT=ROOT/'private/advisor-timing-check-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()


def configure_method(configuration):
    cfg=deepcopy(configuration)
    if 'check_timing' not in cfg['tools']:cfg['tools'].append('check_timing')
    method=cfg['skills']['planning']
    old='Use calculate_dates for arithmetic.'
    new=('Use calculate_dates for arithmetic. Before describing a proposed date as fitting the guest, '
         'use check_timing with the matching saved timing topic; save corrections first. '
         'The result compares that event only. If the date conflicts, explain it as an alternative requiring '
         'a change, not a fit. Unknown transport connections remain conditional.')
    if old not in method['instructions']:raise ValueError('Planning method changed; review before replacement')
    method['instructions']=method['instructions'].replace(old,new,1)
    method['activate_on'].append({'tool':'check_timing','arguments':{}})
    return cfg


def freeze():
    batch.OUT=OUT;batch.URL=URL
    batch.SOURCE=ROOT/'private/advisor-timing-memory-20261211'
    batch.PRIOR_BATCHES=(*PRIOR,'advisor-language-acceptance-20261211','advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211','advisor-constraint-trial-20261211','advisor-timing-memory-20261211',
        'advisor-direct-evidence-20261211','advisor-breadth-v8-20261211','advisor-contact-completion-20261211',
        'advisor-mandarin-options-trial-20261211','advisor-tip-terms-trial-20261211')
    batch.ALLOCATION_CNY=3.18
    batch.freeze(configuration_transform=configure_method)
    manifest=trial.read(OUT/'manifest.json')
    manifest.update(candidate='Add session-sourced date compatibility tool and replace one planning arithmetic instruction. Same timing-memory catalogue, Flash model and original customer tapes.',
        scope='Real #1495 and #1674 development tapes; date proposals remain model-selected. No fixed semantic interception, no legacy source restoration, no default switch. Review stepwise before spending the remaining calibration allocation.')
    manifest['files'][str(Path(__file__).relative_to(ROOT))]=trial.hash_file(Path(__file__))
    trial.write(OUT/'manifest.json',manifest)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','run','settle'])
    p.add_argument('--case',type=int,choices=[1495,1674]);p.add_argument('--turns',type=int,default=1)
    p.add_argument('--repeat',type=int,default=1);a=p.parse_args()
    if a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    else:
        replay.OUT=OUT;replay.URL=URL;a.arm='B';asyncio.run(replay.run(a))
