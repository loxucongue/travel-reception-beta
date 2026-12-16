"""One continuation of the same 12 CNY development allocation, never a new grant."""
import argparse
import asyncio
from hashlib import sha256
import json
import os
from pathlib import Path
from time import monotonic
from types import SimpleNamespace

from sqlalchemy import text
from beta.db import Base, Record, factory, put
from beta.providers import Provider
from scripts import advisor_coaching_trial as prior
from scripts.advisor_coaching_coverage import checked_input
from scripts.advisor_dialogue_nodes import PAIRS, PAIRS_DIGEST, REVIEWED_PAIRS, run_node
from scripts.advisor_coaching_trial import read, write

OUT = prior.MASTER.parent / 'advisor-focus-20261216/flash'
NEXT = OUT / 'verified'
URL = 'sqlite:///' + (OUT/'replays.db').as_posix()
CAP = 4.56
PHASE = 'displayed-offer'
TARGETS = {1979: 4, 870: 5}


def allowance(master, auth, charge):
    if (not master['approved'] or master['authorizations'][-1] != auth or auth['id'] != prior.TASK
            or auth['task_cap_cny'] != 12 or charge < 0 or charge + CAP > auth['task_cap_cny']
            or abs(master['reserved_cny'] - auth['spent_at_start'] - charge) > 1e-6
            or master['reserved_cny'] + CAP + 45 > master['limit_cny']):
        raise ValueError('Review existing spend and protected evaluation allocation')


def reserve():
    auth = read(prior.AUTH)
    receipt = read(prior.FOLDER/'settlement.json')
    spent = receipt['cost_and_reservations_cny']
    with prior.sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        ledger = db.get(Record, 'model-budget')
        b = ledger.payload
        previous = db.get(Record, read(prior.FOLDER/'allocation.json')['master_reservation_id']).payload
        if (previous['model'] != prior.TASK or previous['phase'] != 'flash'
                or previous['status'] != 'settled_allocation' or previous['charged_cny'] != spent
                or previous['child_ledger'] != str(prior.FOLDER/'replays.db')
                or receipt['unresolved_request_count'] or receipt['authorization'] != prior.AUTH.name):
            raise ValueError('Review original allocation')
        allowance(b, auth, spent)
        OUT.mkdir(parents=True, exist_ok=False)
        hold = put(db, 'cost', dict(model=prior.TASK, status='reserved', reserved_cny=CAP, phase=PHASE))
        info = dict(master_reservation_id=hold.id, master_start_cny=b['reserved_cny'], amount_cny=CAP,
                    authorization=prior.AUTH.name, previous_charge=spent, scope=PHASE)
        ledger.payload = dict(b, reserved_cny=b['reserved_cny']+CAP)
        write(OUT/'allocation.json', info)
        db.commit()
    engine, child = factory(URL)
    Base.metadata.create_all(engine)
    with child.begin() as db:
        put(db, 'budget', dict(approved=True, limit_cny=CAP, reserved_cny=0, authorizations=[info]), id='model-budget')


def prepare():
    snap = read(PAIRS.parent/'candidate.json')
    if snap['digest'] != PAIRS_DIGEST or not snap['trial_only'] or snap['model_spec']['model'] != 'deepseek-flash':
        raise ValueError('Unreviewed candidate')
    cases = []
    for path, checksum in REVIEWED_PAIRS.items():
        tape = read(path)
        c = tape['case']
        if (sha256(path.read_bytes()).hexdigest() != checksum or tape['digest'] != PAIRS_DIGEST
                or c['held_out'] or c['privacy_review'] != 'reviewed' or not tape['customer_tape_complete']
                or c != read(prior.TAPES[c['source_conversation_id']])['case']):
            raise ValueError('Invalid source')
        cases.append(c)
    prior.private_key()
    prior.check_balance(CAP)
    reserve()
    (OUT/'nodes').mkdir()
    freeze(cases, snap)


def freeze(cases, snap):
    base = Path(__file__).resolve()
    extras = [base, prior.FOLDER/'settlement.json', *REVIEWED_PAIRS, PAIRS.parent/'candidate.json']
    extras += [base.with_name(name+'.py') for name in ('advisor_coaching_trial','advisor_dialogue_nodes',
                                                       'advisor_coaching_coverage','tibet_trace_check_20261216')]
    prior.freeze_rehearsal(OUT, NEXT.name, cases, snap, CAP, prior.AUTH, prior.TASK, extras)
    write(NEXT/'candidate.json', snap)


def child():
    with factory(URL)[1]() as db:
        return db.get(Record, 'model-budget').payload


def refreeze_before_usage():
    # Preserve a failed diagnostic startup that never reached a provider.
    early = OUT/'next'
    if NEXT.exists() or child()['reserved_cny'] != 0 or not child()['approved']:
        raise ValueError('Only recover an unused phase')
    with factory(URL)[1]() as db:
        if db.query(Record).filter(Record.kind == 'cost').count():
            raise ValueError('An attempt already incurred a reservation')
    snap = read(early/'candidate.json')
    if snap != read(PAIRS.parent/'candidate.json') or snap['digest'] != PAIRS_DIGEST:
        raise ValueError('Changed snapshot')
    for name, expected in read(early/'manifest.json')['files'].items():
        original = prior.MASTER.parent.parent / name
        source = early/'runner-early.py' if original == Path(__file__).resolve() else original
        if sha256(source.read_bytes()).hexdigest() != expected:
            raise ValueError('Frozen inputs changed: ' + name)
    attempted = OUT/'nodes/1979-4-original.json'
    archived = early/attempted.name
    failed = read(archived if archived.exists() else attempted)
    requests = OUT/'requests'/attempted.stem
    if (failed['row']['error'] != 'TypeError' or failed['requests'] or failed['cost_cny']
            or any((early/'empty-requests' if archived.exists() else requests).iterdir())):
        raise ValueError('Unknown failure or provider request')
    if not archived.exists():
        attempted.rename(archived)
        requests.rename(early/'empty-requests')
    freeze(read(early/'cases.json'), snap)


def verified():
    auth = read(OUT/'allocation.json')
    with prior.sessions()() as db:
        b = db.get(Record, 'model-budget').payload
        hold = db.get(Record, auth['master_reservation_id']).payload
        if (not b['approved'] or read(prior.AUTH) != b['authorizations'][-1] or hold['status'] != 'reserved'
                or hold['phase'] != PHASE or hold['model'] != prior.TASK or hold['reserved_cny'] != CAP
                or b['reserved_cny'] + 45 > b['limit_cny'] or auth['previous_charge'] + CAP > 12):
            raise ValueError('No outstanding allocation')
    budget = child()
    if (not budget['approved'] or budget['authorizations'] != [auth] or budget['limit_cny'] != CAP
            or budget['reserved_cny'] >= CAP or (OUT/'settlement.json').exists()):
        raise ValueError('Closed development phase')
    prior.existing.trial.OUT = NEXT
    manifest = prior.existing.trial.verify()
    if manifest['digest'] != PAIRS_DIGEST or read(NEXT/'candidate.json') != read(PAIRS.parent/'candidate.json'):
        raise ValueError('Frozen evidence changed')
    prior.private_key()
    os.environ['DATABASE_URL'] = URL
    os.environ['MODEL_PROFILES'] = json.dumps(read(NEXT/'profiles.json'))
    return read(NEXT/'candidate.json')


async def node(cid):
    snap = verified()
    turn = TARGETS[cid]
    label = f'{cid}-{turn}-original'
    target = OUT/'nodes'/(label+'.json')
    folder = OUT/'requests'/label
    folder.mkdir(parents=True, exist_ok=False)
    evidence = []

    def observe(body):
        evidence.append(checked_input(body, snap))
        write(folder/f'{len(evidence):03d}.json', dict(body=body))

    def provider(profile):
        if os.environ['DATABASE_URL'] != URL or profile != snap['model_spec']['profile']:
            raise ValueError('Wrong ledger or provider')
        return Provider(profile, request_observer=observe)

    start, before = monotonic(), child()['reserved_cny']
    row = await run_node(PAIRS/f'{cid}-B-1.json', turn, snap, provider)
    payload = dict(case=cid, turn=turn, variant='original', digest=snap['digest'], row=row,
                   model='deepseek-flash', source_sha256=row['source_sha256'], requests=evidence,
                   cost_cny=child()['reserved_cny']-before, seconds=monotonic()-start)
    with target.open('x', encoding='utf8') as out:
        json.dump(payload, out, ensure_ascii=False, indent=2)
    print(label, row['job_status'], len(evidence), child()['reserved_cny'], flush=True)
    if row['job_status'] != 'completed':
        raise ValueError('Review failed attempt before continuing')


def continuous():
    verified()
    path = OUT/'nodes/1979-4-original.json'
    verdict = read(OUT/'review.json')
    if (verdict['sha256'] != sha256(path.read_bytes()).hexdigest() or not verdict['evidence']
            or verdict['critical'] or read(path)['row']['job_status'] != 'completed'
            or (NEXT/'D/1979-B-1.json').exists() or (NEXT/'D/requests/1979-B-1').exists()):
        raise ValueError('Review the node and preserve existing attempts')
    args = SimpleNamespace(ids=['1979'], stage=3, repeat=[1], version=NEXT.name, observe_silence=True)
    prior.existing.CAPS[2] = CAP
    asyncio.run(prior.existing.execute(args, NEXT, URL))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('step', choices=['prepare','recover','1979','870','continuous','settle'])
    arg = parser.parse_args().step
    if arg == 'prepare':
        prepare()
    elif arg == 'recover':
        refreeze_before_usage()
    elif arg == 'continuous':
        continuous()
    elif arg == 'settle':
        print(prior.settle(OUT, prior.MASTER, reason='Close displayed-offer development check only.'))
    else:
        asyncio.run(node(int(arg)))
