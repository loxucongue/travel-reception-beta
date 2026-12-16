"""Isolated ten-tape development comparison. Own 15 CNY allocation, no holdout."""
import argparse
import asyncio
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from beta.db import Base, Record, factory, put
from scripts.sales_gate_20261215 import (
    MASTER, check_balance, existing, freeze_rehearsal, read, sessions, settle, write)
from scripts.tibet_decisions_20261216 import WORK, SOURCE, SOURCE_SCRIPT, build
from scripts.tibet_flash_20261216 import FOLDER as PREV, AUTH as PREV_AUTH, PIN

TASK = WORK.name
CAP = 15
AUTH = MASTER.parent / (TASK + '.json')
FOLDER = WORK / 'flash'
URL = 'sqlite:///' + (FOLDER / 'replays.db').as_posix()
DIGEST = 'b5391bf61b8a07f838dbf57367e957866217f1c85684f22432e6ff98224650b3'
FIRST = (870, 1594, 1468, 1658, 1979)
MORE = (1535, 1908, 379, 1781, 1276)


def prepare():
    current = build()
    source = PREV / 'trial/manifest.json'
    cases = read(source)['cases']
    if (hashlib.sha256(json.dumps(cases, sort_keys=True, ensure_ascii=False).encode()).hexdigest() != PIN
            or {c['source_conversation_id'] for c in cases} != set(FIRST + MORE)
            or any(c['held_out'] or c['privacy_review'] != 'reviewed' or
                   len(c['turns']) != len(c['turn_times']) for c in cases)):
        raise ValueError('Check privacy, chronology and tape selection')
    if (current['digest'] != DIGEST or current != read(WORK/'candidate.json')
            or current['model_spec']['model'] != 'deepseek-flash' or not current['trial_only']):
        raise ValueError('Candidate drift')
    check_balance(CAP)
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master = db.get(Record, 'model-budget')
        b = master.payload
        prior = read(PREV_AUTH)
        hold = db.get(Record, read(PREV/'allocation.json')['master_reservation_id']).payload
        used = read(PREV/'settlement.json')['cost_and_reservations_cny']
        if (not b['approved'] or AUTH.exists() or FOLDER.exists()
                or b['authorizations'][-1] != prior or any(a.get('id') == TASK for a in b['authorizations'])
                or hold['model'] != prior['id'] or hold['status'] != 'settled_allocation'
                or hold['charged_cny'] != used or hold['child_ledger'] != str(PREV/'replays.db')
                or not 0 <= used <= prior['task_cap_cny']
                or abs(b['reserved_cny'] - prior['spent_at_start'] - used) > 1e-6
                or b['reserved_cny'] + 45 > b['limit_cny']):
            raise ValueError('Review master ledger, duplicate grant or protected holdout')
        auth = dict(id=TASK, task_cap_cny=CAP, additional_cny=CAP, spent_at_start=b['reserved_cny'],
                    authorized_at=datetime.now(timezone.utc).isoformat(), previous_limit_cny=b['limit_cny'],
                    scope='Flash development only. Five cases before review. Preserve 45 CNY blind allocation.')
        FOLDER.mkdir(exist_ok=False)
        reservation = put(db, 'cost', dict(model=TASK, status='reserved', reserved_cny=CAP, phase='flash'))
        info = dict(master_reservation_id=reservation.id, master_start_cny=b['reserved_cny'],
                    amount_cny=CAP, authorization=AUTH.name, scope=auth['scope'])
        master.payload = dict(b, limit_cny=b['limit_cny'] + CAP, reserved_cny=b['reserved_cny'] + CAP,
                              authorizations=[*b['authorizations'], auth])
        write(AUTH, auth)
        write(FOLDER/'allocation.json', info)
        db.commit()
    engine, child = factory(URL)
    Base.metadata.create_all(engine)
    with child() as db:
        put(db, 'budget', dict(approved=True, limit_cny=CAP, reserved_cny=0, authorizations=[info]),
            id='model-budget')
        db.commit()
    freeze_rehearsal(FOLDER, 'trial', cases, current, CAP, AUTH, TASK,
                     [SOURCE, SOURCE_SCRIPT, source, WORK/'candidate.json', Path(__file__).resolve()])
    write(FOLDER/'trial/candidate.json', current)


def ensure_allocation():
    info = read(FOLDER/'allocation.json')
    with sessions()() as db:
        master = db.get(Record, 'model-budget').payload
        hold = db.get(Record, info['master_reservation_id']).payload
        if (not master['approved'] or read(AUTH) not in master['authorizations']
                or hold['status'] != 'reserved' or hold['reserved_cny'] != CAP or hold['model'] != TASK):
            raise ValueError('No open master allocation')
    with factory(URL)[1]() as db:
        budget = db.get(Record, 'model-budget').payload
        if (not budget['approved'] or budget['limit_cny'] != CAP or not 0 <= budget['reserved_cny'] < CAP
                or budget['authorizations'] != [info] or (FOLDER/'settlement.json').exists()):
            raise ValueError('No open child reservation')


def run(ids):
    ensure_allocation()
    folder = FOLDER/'trial'
    allowed = set(FIRST)
    if set(ids) & set(MORE):
        gate = read(FOLDER/'review.json')
        if (gate['digest'] != DIGEST or not gate['improved'] or gate['critical'] or
                not all(gate['review'].get(str(i)) and read(folder/'D'/f'{i}-B-1.json').get('customer_tape_complete')
                        for i in FIRST)):
            raise ValueError('Gate failed or incomplete')
        allowed.update(MORE)
    if (not ids or not set(ids) <= allowed or read(folder/'manifest.json')['digest'] != DIGEST
            or any((folder/'D'/f'{i}-B-1.json').exists() for i in ids)):
        raise ValueError('Check tape selection or previous attempts')
    existing.CAPS[2] = CAP
    opts = SimpleNamespace(ids=list(map(str, ids)), stage=3, repeat=[1], version='trial', observe_silence=True)
    asyncio.run(existing.execute(opts, folder, URL))


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action', choices=('prepare', 'run', 'settle'))
    parser.add_argument('ids', nargs='*', type=int)
    args = parser.parse_args()
    if args.action == 'prepare':
        prepare()
    elif args.action == 'run':
        run(args.ids)
    else:
        print(settle(FOLDER, MASTER, reason='Development review closed. Retain uncertain charges and blind budget.'))
