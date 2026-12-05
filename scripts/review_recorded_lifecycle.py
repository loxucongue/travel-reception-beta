"""Review a saved lifecycle without rerunning reception or changing its verdict.

This creates supplementary evidence only. Original failures, release and costs
remain intact. The population suite hash pins the original review criteria.
"""
import argparse
import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from sqlalchemy import select
from beta.db import Job, Record, put
from beta.evaluation import ASSESSMENT_PROMPT, assess_case
from beta.providers import Provider, public_profile
from scripts.rehearsal_environment import environment

ROOT = Path('private/lifecycle-20261202')


def source_bundle(db, result_id, root=ROOT):
    result = db.get(Record, result_id)
    if not result or result.kind != 'evaluation_case':
        raise ValueError('Expected a saved lifecycle result')
    job = db.get(Job, result.owner)
    if not job or job.status not in ('completed', 'blocked', 'failed'):
        raise ValueError('Review a terminal job only')
    receipt = json.loads((root / ('population-' + job.id + '.json')).read_text(encoding='utf8'))
    path = (root / receipt['suite_file']).resolve()
    if not path.is_relative_to(root.resolve()):
        raise ValueError('Suite path leaves frozen evidence directory')
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != receipt['suite_sha256']:
        raise ValueError('Frozen suite hash mismatch')
    case = next(c for c in json.loads(raw) if c['id'] == result.payload['case_id'])
    release = db.get(Record, job.payload['release_id'])
    if not release or release.payload['digest'] != receipt['release_digest']:
        raise ValueError('Frozen release mismatch')
    payload = deepcopy(result.payload)
    return {'source_result_id': result.id, 'source_job_id': job.id,
            'source_result_sha256': hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest(),
            'original_failure': payload.get('failure'), 'original_assessment': payload.get('model_assessment'),
            'case': case, 'result': payload, 'snapshot': deepcopy(release.payload),
            'business_time': job.payload['business_time'], 'suite_sha256': receipt['suite_sha256']}


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--result-id', required=True)
    parser.add_argument('--budget-file', required=True)
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    sessions = environment()
    authorization = json.loads(Path(args.budget_file).read_text(encoding='utf8'))
    profiles = json.loads(os.environ['MODEL_PROFILES'])
    profiles['saved-review'] = {**profiles['flash'], 'thinking': 'disabled', 'temperature': 0.2,
        'cumulative_task_ceiling_cny': authorization['task_stop_at_reserved_cny']}
    os.environ['MODEL_PROFILES'] = json.dumps(profiles)
    with sessions() as db:
        bundle = source_bundle(db, args.result_id)
        if args.run and db.scalar(select(Job.id).where(Job.status == 'running', Job.kind.in_(['evaluation', 'learning'])).limit(1)):
            raise ValueError('Wait for current paid evaluation/learning before supplementary review')
    profile = public_profile('saved-review')
    if not args.run:
        print(json.dumps({'status': 'prepared_not_run', 'source_result_id': args.result_id,
                          'model': profile, 'original_result_unchanged': True}))
        return
    from beta.business_clock import frozen_business_time
    payload = {k: v for k, v in bundle.items() if k not in ('case', 'result', 'snapshot')}
    payload.update(judge_model_spec=profile, assessment_prompt_sha256=hashlib.sha256(
        ASSESSMENT_PROMPT.encode()).hexdigest(),
        acceptance_effect='Supplementary model opinion; never replaces the original result or independent review',
        model_assessment=None, failure=None)
    try:
        with frozen_business_time(bundle['business_time']):
            payload['model_assessment'] = await assess_case(Provider, 'saved-review', bundle['case'],
                bundle['result']['fixture'], bundle['result']['dialogue'], bundle['snapshot'], profile)
    except Exception as exc:
        payload['failure'] = type(exc).__name__ + ': ' + str(exc)[:250]
    with sessions() as db:
        record = put(db, 'supplementary_evaluation_review', payload, owner=args.result_id)
        db.commit()
        print(json.dumps({'review_id': record.id, **payload}, ensure_ascii=False))


if __name__ == '__main__':
    asyncio.run(main())
