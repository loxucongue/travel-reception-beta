"""Controlled answer-generation probes over recorded real-customer inputs.

No returned tools are executed. This is a diagnostic, not lifecycle acceptance.
Ephemeral provider reasoning is absent in BOTH arms; original tool evidence,
customer/assistant history and model settings are otherwise identical.
"""
import argparse
import asyncio
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from scripts.causal_replay_20261209 import configure, OUT, read, write
from beta.providers import Provider


def reorder_methods(system):
    start = system.index('\nActive configured methods (')
    middle = system.index('\nRuntime context (', start)
    end = system.index('\nReply in the language of the guest', middle)
    return system[:start] + system[middle:end] + system[start:middle] + system[end:]


async def run(args):
    configure()
    fixture = read(Path(args.request))
    body = deepcopy(fixture['body'])
    system = body['messages'][0]['content']
    if args.arm == 'methods_last':
        system = reorder_methods(system)
    if args.arm == 'focused':
        focus = read(Path(args.focused_file))
        start = system.index('\nRuntime context (')
        end = system.index('\nReply in the language of the guest', start)
        system = system[:start] + '\nRuntime context (manually verified diagnostic evidence; not an autonomous retrieval result):\n' + json.dumps(focus, ensure_ascii=False) + system[end:]
        # Preserve actual guest/assistant prose, including wrong earlier replies.
        # Only tool protocol traffic is replaced by the explicitly reviewed facts.
        body['messages'] = [body['messages'][0]] + [
            {k: v for k, v in m.items() if k in ('role', 'content')}
            for m in body['messages'][1:]
            if m['role'] in ('user', 'assistant') and m.get('content')]
    folder = OUT / 'checkpoints'; folder.mkdir(exist_ok=True)
    if args.exclude_prior_assistant:
        if args.arm != 'focused': raise ValueError('History isolation is a focused diagnostic only')
        body['messages'] = [m for m in body['messages'] if m['role'] != 'assistant']
    label = f'{Path(args.request).parent.name}-{Path(args.request).stem}-{args.arm}-{args.repeat}' + ('-answer-only' if args.answer_only else '') + ('-effort-' + args.effort if args.effort else '') + ('-customer-history' if args.exclude_prior_assistant else '')
    target = folder / (label + '.json')
    if target.exists(): raise ValueError('Do not overwrite an existing paid result')
    record = {'source_request': str(Path(args.request)), 'source_sha256': hashlib.sha256(Path(args.request).read_bytes()).hexdigest(),
        'arm': args.arm, 'repeat': args.repeat, 'scope': __doc__, 'events': [], 'status': 'pending',
        'answer_only_diagnostic': args.answer_only, 'reasoning_effort_override':args.effort,
        'prior_assistant_removed_for_diagnosis': args.exclude_prior_assistant}
    if args.answer_only:
        system += '\nDiagnostic answer-generation phase: tool execution is paused in both comparison arms. Reply to the current guest using the provided evidence, or explain what is still needed. Do not describe unexecuted actions as completed.'
    write(target, record)
    def observer(observed):
        write(folder / (label + '-request.json'), observed)
    try:
        provider = Provider('flash_quality', request_observer=observer)
        if args.effort: provider.cfg = {**provider.cfg, 'reasoning_effort':args.effort}
        async for event in provider.stream(
                system, body['messages'][1:], body.get('tools', []), body['max_tokens'], 180,
                allow_tools=not args.answer_only and body.get('tool_choice') != 'none'):
            if event['type'] != 'continuation': record['events'].append(event)
        record['status'] = 'completed'
    except Exception as exc:
        record['status'] = 'failed'; record['error'] = type(exc).__name__ + ': ' + str(exc)[:120]
    record['answer'] = ''.join(e['text'] for e in record['events'] if e['type'] == 'text')
    record['tools_not_executed'] = [e for e in record['events'] if e['type'] == 'tool']
    write(target, record)
    print(json.dumps({'file': str(target), 'status': record['status'], 'answer': record['answer'],
                      'tools_not_executed': record['tools_not_executed']}, ensure_ascii=False), flush=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--request', required=True)
    parser.add_argument('--arm', choices=['original', 'methods_last', 'focused'], required=True)
    parser.add_argument('--focused-file')
    parser.add_argument('--answer-only', action='store_true')
    parser.add_argument('--effort', choices=['low','high'])
    parser.add_argument('--exclude-prior-assistant', action='store_true')
    parser.add_argument('--repeat', type=int, default=1)
    asyncio.run(run(parser.parse_args()))
