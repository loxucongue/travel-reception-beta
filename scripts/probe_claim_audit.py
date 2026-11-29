"""Paid only with --run, shared ledger, immutable source transcript, no publication."""
import argparse
import asyncio
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from beta.claim_audit import audit_claims, indexed_evidence
from beta.db import uid
from beta.providers import Provider, public_profile
from scripts.rehearsal_environment import environment


async def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--job', required=True)
    parser.add_argument('--provider', choices=['flash', 'pro'], default='pro')
    parser.add_argument('--run', action='store_true')
    args = parser.parse_args()
    source = ROOT / 'docs/tibet-stage1' / f'targeted-replay-{args.job}.json'
    report = json.loads(source.read_text(encoding='utf8'))
    if not args.run:
        print(json.dumps({'paid_calls': False, 'source_cases': len(report['cases'])}))
        return
    environment()
    output = {'source_job': args.job, 'source_sha256': hashlib.sha256(source.read_bytes()).hexdigest(),
              'profile': public_profile(args.provider), 'offline_only': True,
              'business_approval': False, 'cases': []}
    for case in report['cases']:
        row = {'case_id': case['case_id'], 'repeat': case['repeat'],
               'evidence_sources': indexed_evidence(case['dialogue'])['evidence_sources']}
        responses = []
        class RecordedProvider:
            async def stream(self, *a, **kw):
                response = {'text': '', 'usage': []}
                responses.append(response)
                async for event in Provider(args.provider).stream(*a, **kw):
                    if event['type'] == 'text': response['text'] += event['text']
                    elif event['type'] == 'usage': response['usage'].append(event)
                    yield event
        try:
            result = await audit_claims(RecordedProvider(), case['dialogue'])
            row.update(status='completed', audit=result.model_dump())
        except Exception as exc:
            row.update(status='failed', error=type(exc).__name__ + ': ' + str(exc)[:500])
        row['review_responses'] = responses
        output['cases'].append(row)
        if row['status'] == 'failed': break
    path = ROOT / 'docs/tibet-stage1' / f'claim-audit-{args.job}-{uid()}.json'
    path.write_text(json.dumps(output, ensure_ascii=False, indent=2), encoding='utf8')
    print(str(path))


if __name__ == '__main__': asyncio.run(main())
