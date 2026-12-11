"""Single configuration-field comparison, preserving all business methods/data."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.advisor_delivery_style_20261211 import delivery_style
from scripts.settle_lifecycle_20261211 import settle

OUT = ROOT / 'private/advisor-delivery-trial-20261211'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()


def freeze():
    batch.OUT = OUT; batch.URL = URL
    batch.SOURCE = ROOT / 'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES = (*PRIOR, 'advisor-language-acceptance-20261211')
    batch.ALLOCATION_CNY = 3.5
    batch.freeze(configuration_transform=delivery_style)
    manifest = trial.read(OUT / 'manifest.json')
    held = trial.read(ROOT / 'private/advisor-history-20261211/lifecycles/manifest.json')
    real = next(c for c in held['cases'] if c['source_conversation_id'] == 1658)
    manifest['cases'].append(real)
    manifest.update(candidate='Only modes.*.response_style replaced with positive communication examples. Same runtime, source data, skills and tool permissions. Synthetic repeats are tuning evidence, not held-out real customer validation.',
        review_gate='Read full replies and tool/state evidence; do not grade by word count or matching example text. Check assumptions do not turn into facts. Real #1658 is a transfer check for this candidate, previously tested under earlier candidates.')
    for p in (Path(__file__), ROOT / 'scripts/advisor_delivery_style_20261211.py'):
        manifest['files'][str(p.relative_to(ROOT))] = trial.hash_file(p)
    trial.write(OUT / 'manifest.json', manifest)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('action', choices=['freeze', 'run', 'settle'])
    parser.add_argument('--case', type=int); parser.add_argument('--turns', type=int, default=1)
    args = parser.parse_args()
    if args.action == 'freeze': freeze()
    elif args.action == 'settle': print(settle(OUT, ROOT / 'private/real-acceptance.db'))
    else:
        replay.OUT = OUT; replay.URL = URL; args.arm = 'B'; args.repeat = 1
        asyncio.run(replay.run(args))
