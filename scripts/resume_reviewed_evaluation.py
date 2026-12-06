"""Continue untouched diagnostic evidence after a documented scoring false positive.

This local developer command does not approve a release or change model scores.
The existing runner still checks all candidate, suite, model and budget fingerprints.
"""
import argparse
import asyncio
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import select
from beta.config import digest
from beta.db import Job, Record, factory, put


def record_stop_review(db, job_id, review):
    job = db.get(Job, job_id)
    case = db.get(Record, review['result_id'])
    if (not job or job.kind != 'evaluation' or job.status != 'blocked'
            or job.result.get('stop_reason') != 'critical_or_execution_failure'):
        raise ValueError('Only an automatic scoring stop can be reviewed here')
    if (not case or case.kind != 'evaluation_case' or case.owner != job_id
            or digest(case.payload) != review['case_digest']):
        raise ValueError('Case evidence changed or belongs to another evaluation')
    p = case.payload
    if ((p['case_id'], p['repeat']) != (job.result['stopped_case'], job.result['stopped_repeat'])
            or p.get('failure') or not p.get('model_assessment', {}).get('critical_failure')
            or not p.get('dialogue')
            or p['customer_turns_expected'] != p['customer_turns_recorded']):
        raise ValueError('Failed or incomplete execution cannot be cleared by a scoring review')
    release = db.get(Record, job.payload['release_id'])
    if release.payload['digest'] != review['release_digest']:
        raise ValueError('Review does not match this frozen release')
    if (review.get('critical_failure') is not False
            or review.get('reviewer_kind') != 'developer_independent_review'
            or len(review.get('reason', '').strip()) < 30
            or not review.get('evidence')):
        raise ValueError('Independent noncritical decision, rationale and evidence required')
    if db.scalar(select(Job.id).where(Job.kind == 'evaluation', Job.status == 'running')):
        raise ValueError('Another paid evaluation is running')
    record = put(db, 'evaluation_stop_review', {
        **review, 'previous_stop': {'status': job.status, 'result': job.result, 'error': job.error},
        'authority': 'Continue remaining cases only. Original scores unchanged; no publication approval.'
    }, owner=job_id)
    job.status = 'paused'  # Existing runner performs the frozen-version resume checks.
    job.result = {**job.result, 'stop_review_id': record.id}
    db.commit()
    return record.id


async def main(path):
    review = json.loads(path.read_text(encoding='utf8'))
    from scripts import test_method_candidate as candidate_runner
    from scripts import tibet_acceptance as runner
    original = runner.run

    async def resume(args):
        # Validate the exact original candidate and matrix BEFORE changing the stop.
        dry = argparse.Namespace(**vars(args)); dry.run = False; dry.resume = None
        await original(dry)
        output = ROOT / 'private/final-flash-acceptance'
        plan = json.loads((output / 'plan.json').read_text(encoding='utf8'))
        receipt = json.loads((output / (review['job_id'] + '.json')).read_text(encoding='utf8'))
        for key in ('catalogue_digest', 'suite_digest', 'runtime', 'thinking', 'reasoning_effort',
                    'judge_thinking', 'temperature', 'execution_policy', 'scope'):
            if receipt[key] != plan[key]:
                raise ValueError('Frozen candidate changed: ' + key)
        _, sessions = factory('sqlite:///' + (ROOT / 'private/real-acceptance.db').as_posix())
        with sessions() as db:
            record_stop_review(db, review['job_id'], review)
        args.resume = review['job_id']
        return await original(args)

    args = dict(review['invocation'])
    for key in ('method_file', 'pricing_review', 'budget_file'):
        args[key] = ROOT / args[key]
    if args.get('discovery_summary'):args['discovery_summary']=ROOT/args['discovery_summary']
    if args.get('fact_structure'):args['fact_structure']=ROOT/args['fact_structure']
    if args.get('material_facts'):args['material_facts']=ROOT/args['material_facts']
    try:
        runner.run = resume
        await candidate_runner.main(argparse.Namespace(**args))
    finally:
        runner.run = original


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--review', type=Path, required=True)
    parser.add_argument('--run', action='store_true', required=True,
                        help='Resume paid execution under the unchanged authorized budget')
    asyncio.run(main(parser.parse_args().review))
