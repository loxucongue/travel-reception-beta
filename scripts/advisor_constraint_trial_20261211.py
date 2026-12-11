"""One planning-method replacement; frozen diagnostics and continuous tapes."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts import causal_replay_20261209 as replay
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.advisor_constraint_method_20261211 import constraint_method, PLANNING
from scripts.settle_lifecycle_20261211 import settle
from beta.providers import Provider

OUT = ROOT / 'private/advisor-constraint-trial-20261211'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()


def freeze():
    batch.OUT = OUT; batch.URL = URL
    batch.SOURCE = ROOT / 'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES = (*PRIOR, 'advisor-language-acceptance-20261211',
        'advisor-delivery-trial-20261211', 'advisor-context-diagnostic-20261211')
    batch.ALLOCATION_CNY = 4
    batch.freeze(configuration_transform=constraint_method)
    manifest = trial.read(OUT / 'manifest.json')
    source = ROOT / 'private/advisor-history-20261211/lifecycles/manifest.json'
    manifest['cases'] = [deepcopy(c) for c in trial.read(source)['cases']
                         if c['source_conversation_id'] in (1495, 1674)]
    manifest.update(candidate='Only the planning method is replaced with paired business examples distinguishing departure choice from a whole-holiday constraint. No runtime, data, permission or tool change.',
        source_manifest=str(source.relative_to(ROOT)), source_manifest_sha256=trial.hash_file(source),
        acceptance_scope='Real customer tapes under current source facts. Review each branch before continuation; repeated original customer turns are not actual new customer reactions. Three frozen next-response diagnostics are separate from lifecycle evidence.')
    request_source = ROOT / 'private/advisor-calendar-20261211/requests/1495-B-1/008.json'
    body = trial.read(request_source)['body']
    marker = '\nActive configured methods '
    prefix, rest = body['messages'][0]['content'].split(marker, 1)
    heading, tail = rest.split(':\n', 1)
    methods, offset = json.JSONDecoder().raw_decode(tail)
    previous = deepcopy(methods)
    matches = [m for m in methods if m['name'] == 'planning']
    if len(matches) != 1: raise ValueError('Expected one existing planning method')
    matches[0]['instructions'] = PLANNING
    changed = [i for i in range(len(methods)) if methods[i] != previous[i]]
    assert len(changed) == 1
    system = prefix + marker + heading + ':\n' + json.dumps(methods, ensure_ascii=False) + tail[offset:]
    trial.write(OUT / 'probe-input.json', {'source': str(request_source.relative_to(ROOT)),
        'source_sha256': trial.hash_file(request_source), 'system': system,
        'messages': body['messages'][1:], 'tools': body['tools'], 'max_tokens': body['max_tokens']})
    for p in (Path(__file__), ROOT / 'scripts/advisor_constraint_method_20261211.py', OUT / 'probe-input.json'):
        manifest['files'][str(p.relative_to(ROOT))] = trial.hash_file(p)
    trial.write(OUT / 'manifest.json', manifest)


async def probe():
    manifest = trial.read(OUT / 'manifest.json')
    for name, digest in manifest['files'].items():
        if trial.hash_file(ROOT / name) != digest: raise ValueError('Frozen file changed: ' + name)
    replay.OUT = OUT; replay.URL = URL; replay.configure()
    inputs = trial.read(OUT / 'probe-input.json')
    profile = trial.read(OUT / 'configuration.json')['provider']
    target = OUT / 'probe'; target.mkdir(exist_ok=True)
    for n in range(1, 4):
        path = target / f'{n}.json'
        if path.exists(): raise ValueError('Preserve previous diagnostic')
        result = {'status': 'pending', 'output': '', 'tools': [], 'usage': [], 'model_calls': []}
        trial.write(path, result); start = time.monotonic()
        def observe(body): trial.write(target / f'{n}-request.json', {'body': body})
        try:
            async for event in Provider(profile, request_observer=observe).stream(
                    inputs['system'], inputs['messages'], inputs['tools'], inputs['max_tokens'], 120):
                if event['type'] == 'text': result['output'] += event['text']
                elif event['type'] == 'tool':
                    result['tools'].append({k: v for k, v in event.items() if k != 'reasoning_content'})
                elif event['type'] == 'usage': result['usage'].append(event['usage'])
                elif event['type'] == 'model_metadata': result['model_calls'].append(event['metadata'])
            result['status'] = 'recorded'
        except Exception as exc:
            result.update(status='failed', error=type(exc).__name__ + ': ' + str(exc)[:180])
        result['elapsed_seconds'] = round(time.monotonic() - start, 3)
        trial.write(path, result)
        print(json.dumps({'probe': n, 'status': result['status'], 'seconds': result['elapsed_seconds']}), flush=True)
        if result['status'] != 'recorded': return


if __name__ == '__main__':
    parser = argparse.ArgumentParser(); parser.add_argument('action', choices=['freeze', 'probe', 'run', 'settle'])
    parser.add_argument('--case', type=int); parser.add_argument('--turns', type=int, default=1)
    args = parser.parse_args()
    if args.action == 'freeze': freeze()
    elif args.action == 'probe': asyncio.run(probe())
    elif args.action == 'settle': print(settle(OUT, ROOT / 'private/real-acceptance.db'))
    else:
        replay.OUT = OUT; replay.URL = URL; args.arm = 'B'; args.repeat = 1
        asyncio.run(replay.run(args))
