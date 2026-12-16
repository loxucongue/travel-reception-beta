"""Frozen A/B real-customer replays; old context is a test fixture, never runtime fallback.

No model judge, no external send. Complete inputs observed at the provider wire
boundary exclude ephemeral reasoning. Each turn is checkpointed before charging.
"""
import argparse
import asyncio
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import select, text
from beta.db import Base, Record, Job, factory, put, uid
from beta.domain import Customer, TripNeeds
from beta.business_clock import frozen_business_time
from beta.catalog_release import compile_catalog_release
from beta.providers import Provider
from beta.evaluation_checkpoint import save, collect_turn
from beta.evaluation_background import run_background
from scripts.rehearsal_environment import environment

OUT = ROOT / 'private/causal-20261209'
URL = 'sqlite:///' + (OUT / 'replays.db').as_posix()
SOURCE = ROOT / 'private/quality-evidence-20261209/candidate-l'


def read(path): return json.loads(path.read_text('utf8'))
def write(path, data): path.write_text(json.dumps(data, ensure_ascii=False, indent=2), 'utf8')


def configure():
    environment()
    os.environ['DATABASE_URL'] = URL
    os.environ['MODEL_PROFILES'] = (OUT / 'profiles.json').read_text('utf8')
    return factory(URL)[1]


def initialize():
    from beta.budget import reserve
    OUT.mkdir(exist_ok=True)
    if (OUT / 'allocation.json').exists(): raise ValueError('Existing batch; do not reserve again')
    master = environment()
    auth = read(ROOT / 'private/quality-budget-20261208.json')
    with master() as db: start = db.get(Record, 'model-budget').payload['reserved_cny']
    amount = 8.0
    reservation = reserve({'model': 'deepseek-flash-causal-allocation',
        'cumulative_task_ceiling_cny': auth['task_stop_at_reserved_cny']}, amount)
    allocation = {'master_reservation_id': reservation, 'amount_cny': amount, 'master_start_cny': start,
                  'authorization': 'quality-budget-20261208', 'scope': 'Existing funds only, causal evidence and real lifecycle replay'}
    write(OUT / 'allocation.json', allocation)
    profiles = json.loads(os.environ['MODEL_PROFILES'])
    profiles['flash_quality'] = {**profiles['flash'], 'thinking': 'enabled', 'reasoning_effort': 'low'}
    for p in profiles.values(): p['cumulative_task_ceiling_cny'] = amount
    write(OUT / 'profiles.json', profiles)
    os.environ['MODEL_PROFILES'] = json.dumps(profiles)
    cfg = read(SOURCE / 'configuration.json')
    cfg['provider'] = 'flash_quality'
    cfg['policy']['max_output_tokens'] = 8192
    snapshot = compile_catalog_release(cfg, read(SOURCE / 'catalog.json'), trial=True)
    engine, sessions = factory(URL); Base.metadata.create_all(engine)
    with sessions() as db:
        put(db, 'budget', {'approved': True, 'authorizations': [allocation], 'reserved_cny': 0, 'limit_cny': amount}, id='model-budget')
        release = put(db, 'release', snapshot, owner='causal-replay'); db.commit(); rid = release.id
    population_file = OUT / 'replays-private.json'
    if not population_file.exists(): population_file = ROOT / 'private/lifecycle-20261202/replay-candidates-private.json'
    population = read(population_file)
    cases = []
    for cid in [1216, 1270, 1341]:
        case = next(c for c in population['cases'] if c['source_conversation_id'] == cid)
        # Reviewed explicit contact redaction, not an invented travel requirement.
        serial = json.dumps(case, ensure_ascii=False).replace('chouchungwei', 'testguest1216')
        case = json.loads(serial)
        case['mode'] = 'sales'
        case['comparability'] = 'Original customer utterances with newly generated replies. Stop and review any reference/choice divergence. Current catalogue used under historical clocks; not a historical price-accuracy score.'
        cases.append(case)
    files = [*sorted((ROOT / 'beta').glob('*.py')), Path(__file__), OUT / 'baseline_context.py', SOURCE / 'catalog.json', SOURCE / 'configuration.json']
    manifest = {'cases': cases, 'release_id': rid, 'digest': snapshot['digest'], 'model_spec': snapshot['model_spec'],
        'source': str(population_file), 'source_sha256': hashlib.sha256(population_file.read_bytes()).hexdigest(),
        'source_inventory': population['inventory'], 'scope': 'Three real-customer development cases; not held-out acceptance. A/B changes only source_context implementation.',
        'files': {str(f.relative_to(ROOT)): hashlib.sha256(f.read_bytes()).hexdigest() for f in files}}
    write(OUT / 'manifest.json', manifest)
    print(json.dumps({'allocated_existing_cny': amount, 'cases': [c['source_conversation_id'] for c in cases], 'release': rid}))


def pause_replay(db, data):
    """Leave the tape paused, but don't strand a failed child as running."""
    parent = db.get(Job, data['parent_id'])
    pending = data.get('pending') or {}
    if pending.get('stage') == 'turn':
        child = db.get(Job, pending['job_id'])
        if child and child.owner == parent.owner == data['session_id'] and (
                child.kind == 'evaluation_turn' and child.status == 'running'):
            child.status = 'failed'
            child.error = data['failure']
            child.result = {**child.result, 'sent': False}
    parent.status = 'paused'


async def run(args):
    import beta.catalog_runtime as runtime
    manifest = read(OUT / 'manifest.json')
    for name, digest in manifest['files'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != digest:
            raise ValueError('Frozen code changed: ' + name)
    case = next(c for c in manifest['cases'] if c['source_conversation_id'] == args.case)
    market = case.get('simulation_market')
    if market:
        config = read(OUT / 'configuration.json')
        if market not in config['modes'][case['mode']].get('markets', {}):
            raise ValueError('Unknown simulated market for this service mode')
    if args.arm == 'A':
        spec = importlib.util.spec_from_file_location('frozen_baseline', OUT / 'baseline_context.py')
        old = importlib.util.module_from_spec(spec); spec.loader.exec_module(old)
        runtime.source_context = old.source_context
    sessions = configure()
    label = f'{args.case}-{args.arm}-{args.repeat}'
    output_path = OUT / (label + '.json')
    traces = OUT / 'requests' / label; traces.mkdir(parents=True, exist_ok=True)
    active = {'turn': None}
    def observer(body):
        number = len(list(traces.glob('*.json'))) + 1
        write(traces / f'{number:03d}.json', {'case': label, 'turn': active['turn'],
            'scope': 'Actual provider request excluding headers/secrets and ephemeral reasoning_content; customer contact identifiers redacted in the source fixture.',
            'body_sha256': hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode()).hexdigest(), 'body': body})
    def provider(profile): return Provider(profile, request_observer=observer)
    if output_path.exists():
        data = read(output_path)
        if data.get('pending') or data.get('failure'): raise ValueError('Inspect pending/failed call; no automatic replay')
        if data['case'] != case or data['digest'] != manifest['digest']:
            raise ValueError('Frozen inputs or market changed')
        sid, parent_id, checkpoint = data['session_id'], data['parent_id'], data['checkpoint_id']
    else:
        with sessions() as db:
            customer = put(db, 'customer', Customer().model_dump(mode='json'), owner='evaluation:' + label)
            trip = put(db, 'trip', TripNeeds(customer_id=customer.id).model_dump(mode='json'))
            session = put(db, 'session', {'release_id': manifest['release_id'], 'trip_id': trip.id,
                'mode': case['mode'], 'evaluation': label, 'case_id': case['id'],
                **({'market':market} if market else {})}, owner='evaluation:' + label)
            parent = Job(kind='evaluation', status='running', dedup_key=uid(), owner=session.id, payload={'release_id': manifest['release_id']})
            db.add(parent); db.flush(); sid, parent_id, checkpoint = session.id, parent.id, uid()
            save(db, checkpoint, parent_id, session_id=sid, dialogue=[], pending=None); db.commit()
        data = {'label': label, 'case': case, 'arm': args.arm, 'repeat': args.repeat,
            'session_id': sid, 'parent_id': parent_id, 'checkpoint_id': checkpoint, 'digest': manifest['digest'],
            'model_spec': manifest['model_spec'], 'dialogue': [], 'quality_verdict': 'not_reviewed'}
        write(output_path, data)
    done = sum('input' in t for t in data['dialogue'])
    for index in range(done, min(len(case['turns']), done + args.turns)):
        clock, customer_text = case['turn_times'][index], case['turns'][index]
        active['turn'] = index + 1
        data['pending'] = {'stage': 'background', 'turn': index + 1}; write(output_path, data)
        try:
            await run_background(sessions, parent_id, checkpoint, sid, clock, data['dialogue'], provider)
            with frozen_business_time(clock):
                with sessions() as db:
                    session = db.get(Record, sid)
                    from beta.customer_events import receive_customer
                    message = receive_customer(db, session, customer_text, clock)
                    job = Job(kind='evaluation_turn', status='running', dedup_key=uid(), owner=sid,
                              payload={'revision': session.revision, 'message_id': message.id})
                    db.add(job); db.flush(); jid = job.id
                    protected = bool(session.payload.get('handoff'))
                    if protected:
                        job.status = 'cancelled'; job.result = {'action': 'awaiting_human', 'sent': False}
                    save(db, checkpoint, parent_id, pending={'kind': 'turn', 'job_id': jid, 'input': customer_text}); db.commit()
                data['pending'] = {'stage': 'turn', 'turn': index + 1, 'job_id': jid}; write(output_path, data)
                if not protected: await runtime.reception(sessions, jid, provider)
                with sessions() as db:
                    output = collect_turn(db, jid, sid, customer_text)
                    output.update(business_time=clock, source_turn=index + 1)
                    data['dialogue'].append(output)
                    data['spent_and_reserved_cny'] = db.get(Record, 'model-budget').payload['reserved_cny']
                    save(db, checkpoint, parent_id, dialogue=data['dialogue'], pending=None); db.commit()
                data.pop('pending', None); write(output_path, data)
                print(json.dumps({'case': label, 'turn': index + 1, 'status': output['job_status'], 'batch_cost': data['spent_and_reserved_cny']}, ensure_ascii=False), flush=True)
                if output['job_status'] not in ('completed', 'cancelled'): return
        except Exception as exc:
            data['failure'] = type(exc).__name__ + ': ' + str(exc)[:180]; write(output_path, data)
            with sessions() as db:
                pause_replay(db, data)
                db.commit()
            print(data['failure'], flush=True); return
    data['customer_tape_complete'] = sum('input' in t for t in data['dialogue']) == len(case['turns'])
    from beta.replay_timing import observe_tail, timing_audit
    data['timing_audit'] = timing_audit(data['dialogue'], case.get('timeline') or ())
    if data['customer_tape_complete']:
        if getattr(args, 'observe_silence', False) and 'tail' not in data:
            data['pending'] = {'stage': 'silence_observation'}
            write(output_path, data)
            try:
                active['turn'] = 'silence'
                data['tail'] = await observe_tail(sessions, parent_id, checkpoint, sid, data['dialogue'], provider)
                data.pop('pending')
            except Exception as exc:
                data['failure'] = type(exc).__name__ + ': ' + str(exc)[:180]
                with sessions() as db:
                    pause_replay(db, data)
                    db.commit()
                raise
            finally:
                with sessions() as db:
                    data['spent_and_reserved_cny'] = db.get(Record, 'model-budget').payload['reserved_cny']
                write(output_path, data)
        with sessions() as db:
            parent = db.get(Job, parent_id); parent.status = 'completed'; db.commit()
    write(output_path, data)


def settle():
    if (OUT / 'settlement.json').exists(): raise ValueError('Already settled')
    child = configure()
    with child() as db:
        assert not db.scalar(select(Job.id).where(Job.status == 'running').limit(1))
        budget = db.get(Record, 'model-budget'); spent = float(budget.payload['reserved_cny'])
        costs = [{'id': r.id, **r.payload} for r in db.scalars(select(Record).where(Record.kind == 'cost'))]
        budget.payload = {**budget.payload, 'approved': False, 'closed_reason': 'Causal batch ended, unresolved reservations retained'}
        for task in db.scalars(select(Job).where(Job.status == 'evaluation_pending')):
            task.status = 'cancelled'; task.result = {'reason': 'outside_frozen_replay_window'}
        db.commit()
    allocation = read(OUT / 'allocation.json')
    master = environment()
    with master() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        reservation = db.get(Record, allocation['master_reservation_id']); assert reservation.payload['status'] == 'reserved'
        budget = db.get(Record, 'model-budget'); before = float(budget.payload['reserved_cny'])
        after = before - allocation['amount_cny'] + spent
        budget.payload = {**budget.payload, 'reserved_cny': after}
        reservation.payload = {**reservation.payload, 'status': 'settled_allocation', 'charged_cny': spent, 'child_ledger': str(OUT / 'replays.db')}
        db.commit()
    receipt = {'cost_and_reservations_cny': spent, 'known_cost_cny': sum(c.get('charged_cny', 0) for c in costs),
        'unresolved': [c for c in costs if c['status'] in ('reserved', 'completed_reserved')],
        'remaining_authorized_cny': read(ROOT / 'private/quality-budget-20261208.json')['task_stop_at_reserved_cny'] - after}
    write(OUT / 'settlement.json', receipt); print(json.dumps(receipt, ensure_ascii=False))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=['init', 'run', 'settle'])
    parser.add_argument('--case', type=int, choices=[1216, 1270, 1341])
    parser.add_argument('--arm', choices=['A', 'B'], default='B')
    parser.add_argument('--repeat', type=int, default=1)
    parser.add_argument('--turns', type=int, default=1)
    parser.add_argument('--observe-silence', action='store_true', help='Run scheduled work after final input within the same budget')
    args = parser.parse_args()
    if args.action == 'init': initialize()
    elif args.action == 'settle': settle()
    else: asyncio.run(run(args))
