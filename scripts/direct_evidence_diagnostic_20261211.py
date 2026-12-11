"""Offline causal test: resolve lossless references, keep business inputs unchanged."""
import argparse
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts import advisor_context_diagnostic_20261211 as diagnostic
from scripts import advisor_receipts_trial_20261211 as batch
from scripts import advisor_trial_20261211 as trial
from scripts.advisor_language_acceptance_20261211 import PRIOR
from scripts.settle_lifecycle_20261211 import settle
from beta.providers import Provider
from scripts import causal_replay_20261209 as replay
import time

OUT = ROOT / 'private/advisor-direct-evidence-20261211'
CASES = {'departure': '1495-B-1/008.json'}


def direct_messages(messages):
    definitions = {}
    result = deepcopy(messages)

    def resolve(value, stack=()):
        if isinstance(value, list): return [resolve(v, stack) for v in value]
        if not isinstance(value, dict): return value
        if set(value) == {'tool_value_ref'}:
            key = value['tool_value_ref']
            if key in stack: raise ValueError('Cyclic reference')
            if key not in definitions: raise ValueError('Missing reference')
            return resolve(definitions[key], (*stack, key))
        return {k: resolve(v, stack) for k, v in value.items()}

    for message in result:
        if message['role'] != 'tool': continue
        value = json.loads(message['content'])
        if 'tool_values_by_ref' in value and 'data' in value:
            for key, entry in value['tool_values_by_ref'].items():
                if key in definitions and definitions[key] != entry: raise ValueError('Conflicting reference')
                definitions[key] = entry
            value = resolve(value['data'])
        value = diagnostic.expand_evidence(value)
        message['content'] = json.dumps(value, ensure_ascii=False)
    return result


def prepare():
    output = {}
    for name, relative in CASES.items():
        source = ROOT / 'private/advisor-timing-memory-20261211/requests' / relative
        body = trial.read(source)['body']
        prefix, rest = body['messages'][0]['content'].split(diagnostic.MARKER, 1)
        packed, end = json.JSONDecoder().raw_decode(rest)
        system = prefix + diagnostic.MARKER + json.dumps(diagnostic.expand_evidence(packed), ensure_ascii=False) + rest[end:]
        messages = direct_messages(body['messages'][1:])
        output[name] = {'source': str(source.relative_to(ROOT)), 'source_sha256': trial.hash_file(source),
            'systems': {'A': body['messages'][0]['content'], 'B': system},
            'messages': {'A': body['messages'][1:], 'B': messages}, 'tools': body['tools'],
            'max_tokens': body['max_tokens'], 'model': body['model'],
            'chars': {arm: len(sys) + len(json.dumps(msg, ensure_ascii=False)) for arm, sys, msg in
                      [('A', body['messages'][0]['content'], body['messages'][1:]), ('B', system, messages)]}}
    return output


def freeze():
    prepared = prepare()
    batch.OUT = OUT; batch.URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()
    batch.SOURCE = ROOT / 'private/advisor-language-acceptance-20261211'
    batch.PRIOR_BATCHES = (*PRIOR, 'advisor-language-acceptance-20261211', 'advisor-delivery-trial-20261211',
        'advisor-context-diagnostic-20261211', 'advisor-constraint-trial-20261211', 'advisor-timing-memory-20261211')
    batch.ALLOCATION_CNY = 1
    batch.freeze()
    trial.write(OUT / 'inputs.json', prepared)
    manifest = trial.read(OUT / 'manifest.json')
    manifest.update(candidate='Resolve context source indexes and tool-value indexes to original values. Same methods, facts, prior replies, customer events, tool contracts and Flash profile. No runtime adoption.',
        scope='One real frozen next-response node x A/B x three repeats; not independent lifecycles. New tool calls are recorded, not executed. Historical erroneous assistant replies remain in both arms.')
    for p in (Path(__file__), OUT / 'inputs.json'):
        manifest['files'][str(p.relative_to(ROOT))] = trial.hash_file(p)
    trial.write(OUT / 'manifest.json', manifest)


async def run(case):
    for name, digest in trial.read(OUT / 'manifest.json')['files'].items():
        if trial.hash_file(ROOT / name) != digest: raise ValueError('Frozen code changed: ' + name)
    replay.OUT = OUT; replay.URL = 'sqlite:///' + (OUT / 'replays.db').as_posix(); replay.configure()
    profile = trial.read(OUT / 'configuration.json')['provider']
    value = trial.read(OUT / 'inputs.json')[case]
    target = OUT / 'results'; target.mkdir(exist_ok=True)
    for repeat in range(1, 4):
        for arm in ('A', 'B') if repeat % 2 else ('B', 'A'):
            path = target / f'{case}-{arm}-{repeat}.json'
            if path.exists(): raise ValueError('Preserve previous results')
            result = {'case': case, 'arm': arm, 'repeat': repeat, 'status': 'pending', 'output': '', 'tools': [], 'usage': []}
            trial.write(path, result); start = time.monotonic()
            def observe(body): trial.write(target / f'{case}-{arm}-{repeat}-request.json', {'body': body})
            try:
                async for event in Provider(profile, request_observer=observe).stream(value['systems'][arm], value['messages'][arm], value['tools'], value['max_tokens'], 120):
                    if event['type'] == 'text': result['output'] += event['text']
                    elif event['type'] == 'tool': result['tools'].append({k:v for k,v in event.items() if k!='reasoning_content'})
                    elif event['type'] == 'usage': result['usage'].append(event['usage'])
                result['status'] = 'recorded'
            except Exception as exc:
                result.update(status='failed', error=type(exc).__name__ + ': ' + str(exc)[:180])
            result['elapsed_seconds'] = round(time.monotonic()-start, 3); trial.write(path, result)
            print(json.dumps({k:result[k] for k in ('case','arm','repeat','status','elapsed_seconds')}), flush=True)
            if result['status'] != 'recorded': return


if __name__ == '__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['inspect','freeze','run','settle']);p.add_argument('--case',choices=list(CASES));a=p.parse_args()
    if a.action=='inspect':print(json.dumps({k:v['chars'] for k,v in prepare().items()}))
    elif a.action=='freeze':freeze()
    elif a.action=='settle':print(settle(OUT,ROOT/'private/real-acceptance.db'))
    elif a.case:asyncio.run(run(a.case))
    else:p.error('--case required')
