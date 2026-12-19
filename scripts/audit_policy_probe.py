"""Offline audit for advisor_policy_probe trials. Never read API credentials."""
from collections import Counter
from copy import deepcopy
import json
from pathlib import Path
import re
import sqlite3

from beta.config import digest
from scripts.advisor_policy_probe import FOCUS, METHODS
from scripts.replay_integrity import assert_wire_prefix


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def comparable_input(body):
    """Ignore generated event/record identifiers and the three intervention slots only."""
    data = deepcopy(body)
    lines = data['messages'][0]['content'].split('\n')
    mi, fi = lines.index(METHODS)+1, lines.index(FOCUS)+1
    focus = json.loads(lines[fi])
    decision = focus['turn_task'].pop('advisor_method', None)
    focus.get('service_practice', {}).pop('method', None)
    focus['turn_task'].get('contact', {}).pop('check', None)
    methods = json.loads(lines[mi])
    contact = next((m for m in methods if m['name'] == 'contact'), None)
    if contact is None:
        if not isinstance(decision, str):
            raise ValueError('Missing contact method at both locations')
        contact = dict(name='contact', instructions=decision)
        methods.append(contact)
    _, delimiter, rest = contact['instructions'].partition('Record actual channel choice')
    if not delimiter:
        raise ValueError('Operational instructions missing')
    contact['instructions'] = delimiter + rest
    for n, item in [(mi, methods), (fi, focus)]:
        lines[n] = json.dumps(item, ensure_ascii=False, sort_keys=True)
    data['messages'][0]['content'] = '\n'.join(lines)
    # Relative identity matters: repeated mentions must resolve to the same event.
    ids = {}
    # Candidate release digests necessarily differ. Keep source/document hashes intact.
    first = data['messages'][0]
    first['content'] = re.sub(r'("release_digest":\s*")[0-9a-f]{64}"', r'\1@release"', first['content'])
    return re.sub(r'(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])',
                  lambda m: ids.setdefault(m[0], f'@{len(ids)}'),
                  json.dumps(data, ensure_ascii=False, sort_keys=True))


def check_requests(path, arm, node, old_method):
    record = read(path/'result.json') if (path/'result.json').is_file() else None
    row = record or read(path/'failure.json')
    files = sorted(path.glob('[0-9][0-9][0-9].json'))
    if len(files) != len(row['requests']) or not files:
        raise ValueError('Missing request trace')
    bodies = [read(f) for f in files]
    expected = [{'role':e['role'], 'content':e['content']} for e in node['prior']]
    expected.extend({'role':'user', 'content':p['input']} for p in node['parts'])
    expected = expected[-40:]
    for body, ref in zip(bodies, row['requests'], strict=True):
        if (digest(body) != ref or body['model'] != 'deepseek-flash'
                or body['reasoning_effort'] != 'low' or body['thinking']['type'] != 'enabled'):
            raise ValueError('Changed request or model')
        for turn in body['messages']:
            if 'reasoning_content' in turn:
                raise ValueError('Unexpected private continuation')
        first = body['messages'][1:1+len(expected)]
        actual = [{'role':m['role'], 'content':re.sub(r'^\[event_id=[^\]]+\] ', '', m['content'])}
                  for m in first]
        assert_wire_prefix({'messages':[{}, *actual]}, expected)
    crossover = arm != 'B' and any(
        old_method in (m.get('content') or '') for b in bodies for m in b['messages'])
    if record:
        calls = row['metrics']['model_calls']
        if (row['node_digest'] != digest(node) or row['job_status'] != 'completed'
                or row['metrics'].get('sent') or len(calls) != len(bodies)
                or any(c['returned_model'] != 'deepseek-flash' for c in calls)):
            raise ValueError('Incomplete or inconsistent result')
    return dict(crossover=crossover, first=digest(comparable_input(bodies[0])),
                events=len(bodies), completed=bool(record), failure=row.get('error', ''))


def verify_batch(base, folders, old_method, *, requested=None):
    result = []
    for folder in folders:
        for source in sorted(folder.glob('*T*.json')):
            if not source.stem.split('T')[0].isdigit():
                continue
            node = read(source)
            names = requested[source.stem] if requested is not None else 'ABC'
            if sorted(names) not in (['A','B','C'], ['C']):
                raise ValueError('Only complete blocks or a budget-interrupted C may be recorded')
            arms = {a:check_requests(folder/source.stem/a, a, node, old_method) for a in names}
            if len({a['first'] for a in arms.values()}) != 1:
                raise ValueError('Unbalanced first request: ' + source.stem)
            result.append(dict(case=source.stem, folder=folder.relative_to(base).as_posix(), arms=arms,
                               eligible=len(arms)==3 and all(a['completed'] and not a['crossover'] for a in arms.values())))
    if requested is not None and Counter(i['case'] for i in result) != Counter(requested.keys()):
        raise ValueError('Different completion set')
    db_uri = (base/'replays.db').resolve().as_uri()+'?mode=ro'
    with sqlite3.connect(db_uri, uri=True) as db:
        costs = [json.loads(q[0]) for q in db.execute("select payload from records where kind='cost'")]
        for entry in result:
            for arm, trace in entry['arms'].items():
                if not trace['completed']:
                    continue
                original = read(base/entry['folder']/entry['case']/arm/'result.json')
                messages = db.execute(
                    "select payload from records where kind='message' and json_extract(payload,'$.job_id')=?",
                    (original['job_id'],)).fetchall()
                if original['output'] and (len(messages)!=1 or
                        json.loads(messages[0][0]).get('content') != original['output']):
                    raise ValueError('Rendered response differs from committed rehearsal')
        delivered = [json.loads(q[0]) for q in db.execute(
            "select payload from records where kind in ('presentation','contact_invitation')")]
    attempts = [a for entry in result for a in entry['arms'].values()]
    blocked = sum(a['failure'] == 'BudgetExhausted' for a in attempts)
    if (sum(a['events'] for a in attempts)-blocked != len(costs)
            or any(z.get('delivery_confirmed') or z.get('sent') for z in delivered)):
        raise ValueError('Call or side-effect accounting mismatch')
    settlement = read(base/'settlement.json')
    if abs(sum(c.get('charged_cny', c['reserved_cny']) for c in costs)
           - settlement['cost_and_reservations_cny']) > 1e-7:
        raise ValueError('Cost mismatch')
    return dict(triplets=result, calls=len(costs), blocked=blocked,
                complete=sum(a['completed'] for a in attempts),
                cost_cny=settlement['cost_and_reservations_cny'],
                statuses=dict(Counter(c['status'] for c in costs)))


def complete_interrupted(original, supplement):
    """Use both original controls. A completed candidate may never be replaced."""
    src, new = original['arms'], supplement['arms']
    if (original['case'] != supplement['case'] or set(src) != set('ABC') or set(new) != {'C'}
            or src['C']['completed'] or src['C']['failure'] != 'BudgetExhausted'
            or not all(x['completed'] and not x['crossover'] for x in [src['A'],src['B'],new['C']])
            or len({x['first'] for x in [*src.values(), new['C']]}) != 1):
        raise ValueError('Invalid continuation of an interrupted comparison')
    return dict(case=original['case'], arms={**src, **new}, eligible=True, resumed=True)
