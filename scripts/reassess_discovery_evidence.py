"""Reassess an unchanged diagnostic transcript; never overwrites original verdict."""
import argparse
import asyncio
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.db import Job, Record, uid
from beta.providers import Provider
from beta.evaluation import assess_case, load_suite
from scripts.rehearsal_environment import environment


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--job', required=True)
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    if not args.run:
        print('No paid request; supply --run explicitly.')
        return
    sessions = environment()
    report = json.loads((ROOT / 'docs/tibet-stage1' / f'targeted-replay-{args.job}.json').read_text(encoding='utf8'))
    with sessions() as db:
        job = db.get(Job, args.job)
        snapshot = db.get(Record, job.payload['release_id']).payload
    row = report['cases'][0]
    case = next(c for c in load_suite() if c['id'] == row['case_id'])
    verdict = await assess_case(Provider, snapshot['config']['provider'], case,
                              row['fixture'], row['dialogue'], snapshot)
    output = {'source_job': args.job, 'transcript_changed': False,
              'original_verdict': row['model_assessment'], 'new_verdict': verdict,
              'business_approval': False}
    path = ROOT / 'docs/tibet-stage1' / f'evidence-reassessment-{args.job}-{uid()}.json'
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf8')
    print(str(path))


if __name__ == '__main__':
    asyncio.run(main())
