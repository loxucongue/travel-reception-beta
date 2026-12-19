"""Verify frozen P0 evidence locally. Does not open credentials or start jobs."""
from collections import Counter
from contextlib import closing
import hashlib
import json
import math
from pathlib import Path
import sqlite3
from statistics import median

from beta.config import digest
from scripts.advisor_policy_probe import FOCUS
from scripts.audit_policy_probe import check_requests, read
from scripts.sales_decision_trial import CONTROL, STAGES, method_text

ROOT = Path(__file__).resolve().parents[1]
BASE = ROOT / 'private/field-guide-20261218/flash'


def require(condition, message):
    if not condition:
        raise ValueError(message)


def ledger(path):
    return closing(sqlite3.connect(path.resolve().as_uri() + '?mode=ro', uri=True))


def payload(db, identity):
    return json.loads(db.execute('SELECT payload FROM records WHERE id=?', (identity,)).fetchone()[0])


def audit_step(folder, baseline, previous):
    freeze = read(folder / 'freeze.json')
    keys = freeze['order']
    targeted = folder.name == 'three-fix'
    original = baseline['inputs']
    expected = ['1535T3','870T5','1979T3','1813T2','870T3','1979T6','1468T4','1276T2'] if targeted else baseline['order']
    require(freeze['nodes'] == {k:original[k] for k in expected} and keys == expected
            and freeze['control'] == CONTROL and len(set(keys)) == len(keys) == len(expected),
            'Wrong comparison set')
    for name, hashed in freeze['runtime'].items():
        source = ROOT / name.replace('\\', '/')
        require(hashlib.sha256(source.read_bytes()).hexdigest() == hashed, 'Source drift: ' + name)
    runtime = {k.replace('\\','/').split('/frozen_runtime/beta/')[1]:v for k,v in freeze['runtime'].items()
               if '/frozen_runtime/beta/' in k.replace('\\','/')}
    require(runtime and freeze['stage'] == ('three' if targeted else folder.name), 'Missing runtime')
    notes = read(folder / 'review.json')
    missing = [k for k in keys if not (folder/k).exists()]
    failed = [k for k in keys if (folder/k/'failure.json').is_file()]
    require(targeted or not (missing or failed), 'Incomplete main trial')
    require(keys[len(keys)-len(missing):] == missing, 'Non-contiguous stop')
    require(set(notes) == set(keys) - set(missing) - set(failed) and
            all(s.strip() for s in notes.values()), 'Incomplete notes')
    response_times, first, jobs = [], {}, set()
    events = 0
    stage = 'three' if targeted else folder.name
    for key in keys:
        trace = folder / key
        if key in missing:
            continue
        node = read(folder / (key + '.json'))
        require(digest(node) == freeze['nodes'][key], 'Input drift ' + key)
        proof = check_requests(trace, 'C', node, previous)
        if key in failed:
            require(not proof['completed'] and not proof['crossover'] and
                    proof['failure']=='RemoteProtocolError', 'Check interrupted request ' + key)
            events += proof['events'] - 1
            continue
        require(proof['completed'] and not proof['crossover'], 'Unverified request ' + key)
        for file in trace.glob('[0-9][0-9][0-9].json'):
            lines = read(file)['messages'][0]['content'].splitlines()
            decision = json.loads(lines[lines.index(FOCUS) + 1])['turn_task']
            require(decision['advisor_method'].startswith(method_text()), 'Method missing ' + key)
        first[key] = proof['first']
        events += proof['events']
        outcome = read(trace / 'result.json')
        jobs.add(outcome['job_id'])
        response_times.append(outcome['metrics']['total_seconds'])
    for key in (() if targeted else ('870T3', '1979T6')):
        require(first[key] == first[key+'r'], 'Different initial model input ' + key)
    incomplete = failed.copy()
    for attempt in (folder / 'interrupted').glob('*/failure.json'):
        key = attempt.parent.name
        evidence = check_requests(attempt.parent, 'C', read(folder/(key+'.json')), previous)
        require(not evidence['completed'] and evidence['events'] == 1 and
                evidence['failure'] == 'RemoteProtocolError' and not evidence['crossover']
                and evidence['first'] == first[key], 'Unexpected retry')
        incomplete.append(key)
    allocation = read(folder / 'allocation.json')
    receipt = read(folder / 'settlement.json')
    with ledger(folder / 'replays.db') as db:
        release = payload(db, read(folder / 'release.json')['rid'])
        require(release['trial_only'] and release['digest'] == freeze['candidate'] ==
                allocation['candidate_digest'] == digest({k:v for k,v in release.items() if k!='digest'}),
                'Wrong release')
        cfg = release['config']
        require(bool(cfg['delivery_choices'].get('single_delivery')) == (stage != 'one')
                and bool(cfg.get('service_groups')) == (stage == 'three'), 'Incorrect trial switches')
        completed = {row[0] for row in db.execute("SELECT id FROM jobs WHERE status='completed'")}
        require(len(jobs) == len(notes) and jobs == completed, 'Job mismatch')
        for job in completed:
            owner, result = db.execute('SELECT owner,result FROM jobs WHERE id=?', (job,)).fetchone()
            result = json.loads(result)
            session = payload(db, owner)
            require(session['evaluation']=='policy-prefix' and
                    session['release_id']==read(folder/'release.json')['rid'], 'Wrong session')
            if 'sent' not in result:
                require(result.get('completion_scope')=='ordinary' and
                        payload(db,result['message_id'])['job_id']==job, 'Unproven plain draft')
            else:
                require(result['sent'] is False, 'External message')
        flags = dict(db.execute('SELECT status,count(*) FROM jobs GROUP BY status'))
        require(flags.get('failed',0) == len(incomplete) and
                not set(flags) - {'completed','cancelled','failed'}, 'Non-terminal job in replay')
        costs = [json.loads(t[0]) for t in db.execute("SELECT payload FROM records WHERE kind='cost'")]
        unknown = [x for x in costs if x['status']=='reserved']
        settled = [x for x in costs if x['status']=='settled_upper_bound']
        require(len(costs) == events + len(incomplete) and len(unknown)==len(incomplete)
                and len(settled)==events and all(x['model']=='deepseek-flash' for x in costs),
                'Unmatched model calls')
        reserved = math.fsum(x['reserved_cny'] for x in unknown)
        known = math.fsum(x['charged_cny'] for x in settled)
        charged = known + reserved
        require(receipt['unresolved_request_count'] == len(unknown)
                and math.isclose(known,receipt['known_cost_cny']) and charged <= allocation['amount_cny'] == (1.90 if targeted else 4)
                and math.isclose(charged,receipt['cost_and_reservations_cny']), 'Batch balance')
        counts = Counter(row[0] for row in db.execute("SELECT kind FROM records"))
        require(counts['model_call'] == events, 'Call ledger mismatch')
    return dict(stage=folder.name, digest=freeze['candidate'], runtime=digest(runtime),
                inputs=len(set(freeze['nodes'].values())),
                calls=events, reviewed=len(notes), not_started=missing, charges=round(charged,8),
                interrupted=incomplete, reserved=reserved, known=round(known,8),
                jobs=flags, invitations=counts['contact_invitation'], tools=counts['tool'],
                median_s=round(median(response_times),2), max_s=round(max(response_times),2))


def audit():
    reference = read(BASE/'guide-three-19/freeze.json')
    old = read(ROOT / 'seed/decision-support-20261219.json')['contact']
    account = read(ROOT/'private/p0-sales-20261219.json')
    start = account['spent_at_start']
    totals = []
    with ledger(ROOT/'private/real-acceptance.db') as master:
        for stage in (*STAGES, 'three-fix'):
            folder = BASE/'p0-19'/stage
            step = audit_step(folder, reference, old)
            allocation = read(folder/'allocation.json')
            if stage == 'three-fix':
                require(totals[-1]['charges'] + allocation['amount_cny'] <= 4 and
                        step['digest'] == totals[-1]['digest'], 'Third arm cap or configuration drift')
            hold = payload(master, allocation['master_reservation_id'])
            require(math.isclose(start,allocation['master_start_cny']) and
                    hold['status']=='settled_allocation' and hold['model']==account['id'] and
                    math.isclose(step['charges'],hold['charged_cny']), 'Master charge mismatch')
            start += step['charges']
            totals.append(step)
        master_entry = payload(master, 'model-budget')
        reservations = [json.loads(raw) for raw, in master.execute("SELECT payload FROM records WHERE kind='cost'")]
        holds = [row for row in reservations if row.get('model')==account['id']]
        require(len(holds)==len(totals) and all(h['status']=='settled_allocation' for h in holds),
                'Unaccounted reservation')
        require(account in master_entry['authorizations'] and
                master_entry['reserved_cny']+1e-7 >= start and
                start-account['spent_at_start'] <= account['task_cap_cny'] == 12 and
                start + account['protected_cny'] <= account['previous_limit_cny'] + 12, 'Budget mismatch')
    return dict(steps=totals, total_cny=round(start-account['spent_at_start'],8))


if __name__ == '__main__':
    print(json.dumps(audit(), indent=2))
