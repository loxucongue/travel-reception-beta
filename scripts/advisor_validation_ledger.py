"""Development-only, incremental grant. Never draw on the independent acceptance allowance."""
from contextlib import contextmanager
from datetime import datetime, timezone
from math import isclose, isfinite
from pathlib import Path

from sqlalchemy import select, text

from beta.db import Base, Record, factory, put
from scripts import advisor_quality_cycle as old
from scripts.advisor_quality_cycle import MASTER, read, write, require, budget

TASK = 'advisor-validation-20261217'
WORK = MASTER.parent / TASK
AUTH = WORK.with_suffix('.json')
CAPS = {'baseline': 8, 'facts': 12, 'sales': 12, 'full': 18}
LIMIT = 50
PROTECTED = 45


def equal(a, b):
    return isclose(a, b, abs_tol=1e-6, rel_tol=0)


def url(stage):
    return 'sqlite:///' + (WORK/stage/'replays.db').as_posix()


@contextmanager
def exclusive(stage):
    """Lock across the whole async process. A stale lock must be checked, never stolen."""
    path = WORK.parent / (TASK + '.lock')
    with path.open('x', encoding='utf8') as f:
        f.write(stage)
    try:
        yield
    finally:
        path.unlink()


def check_profile(p):
    prices = p['prices_cny_million']
    require(p['model'] == 'deepseek-flash' and p['base_url'] == 'https://api.deepseek.com'
            and p['key_env'] == 'BETA_TEST_MODEL_KEY' and p['thinking'] == 'enabled'
            and p['reasoning_effort'] == 'low'
            and all(isfinite(prices[k]) and prices[k] > 0 for k in ('input', 'output', 'cached'))
            and prices['cached'] <= prices['input'], 'Invalid profile, provider or prices')


def child_cost(stage):
    with factory(url(stage))[1]() as db:
        return budget(db).payload['reserved_cny']


def check_child(b, costs, info, approved):
    require(b['approved'] is approved and b['limit_cny'] == info['amount_cny']
            and b['authorizations'] == [info], 'Wrong rehearsal budget')
    billed = 0
    for row in costs:
        amount = row['reserved_cny']
        require(row['model'] == 'deepseek-flash' and 0 < amount <= info['amount_cny'],
                'Bad reservation')
        if row['status'] == 'settled_upper_bound':
            actual = row['charged_cny']
            require(0 <= actual <= amount + 1e-8, 'Audit provider estimate before continuing')
            billed += actual
        else:
            require(row['status'] in ('reserved', 'completed_reserved') and 'charged_cny' not in row,
                    'Unknown ledger entry')
            billed += amount
    require(equal(billed, b['reserved_cny']) and billed <= info['amount_cny'] + 1e-8,
            'Held and known charges do not reconcile')
    return billed


def check_previous(db, b):
    prior = read(old.AUTH)
    receipt = read(old.WORK/'settlement.json')
    hold = db.get(Record, read(old.WORK/'allocation.json')['master_reservation_id']).payload
    require(prior == b['authorizations'][-1] and receipt['authorization'] == old.AUTH.name
            and hold['model'] == old.TASK and hold['status'] == 'settled_allocation'
            and hold['child_ledger'] == str(old.WORK/'replays.db')
            and hold['charged_cny'] == receipt['cost_and_reservations_cny'] <= prior['task_cap_cny']
            and equal(b['reserved_cny'], prior['spent_at_start'] + hold['charged_cny'])
            and not any(a.get('id') == TASK for a in b['authorizations'])
            and not WORK.exists() and not AUTH.exists(), 'Reconcile preceding grant')


def verify_grant(db, b, stage, *, active):
    auth = read(AUTH)
    require(auth == b['authorizations'][-1] and auth['id'] == TASK and auth['phases'] == CAPS
            and auth['task_cap_cny'] == auth['additional_cny'] == LIMIT == sum(CAPS.values())
            and equal(b['limit_cny'], auth['previous_limit_cny'] + LIMIT)
            and b['approved'] and b['limit_cny'] >= b['reserved_cny'] + PROTECTED,
            'Invalid grant or protected funds')
    start = auth['spent_at_start']
    for phase, cap in CAPS.items():
        if phase == stage and not active:
            break
        folder = WORK / phase
        info = read(folder/'allocation.json')
        hold = db.get(Record, info['master_reservation_id']).payload
        require(info['amount_cny'] == hold['reserved_cny'] == cap and info['phase'] == phase == hold['phase']
                and equal(info['master_start_cny'], start) and info['authorization'] == AUTH.name
                and hold['model'] == TASK, 'Wrong reservation')
        if phase == stage:
            require(hold['status'] == 'reserved' and not (folder/'settlement.json').exists(), 'Closed stage')
            start += cap
            break
        receipt = read(folder/'settlement.json')
        require(hold['status'] == 'settled_allocation'
                and hold['child_ledger'] == receipt['child_ledger'] == str(folder/'replays.db')
                and hold['charged_cny'] == receipt['cost_and_reservations_cny'] <= cap
                and receipt['authorization'] == AUTH.name, 'Unreconciled child')
        start += hold['charged_cny']
    require(equal(start, b['reserved_cny']) and start <= auth['spent_at_start'] + LIMIT + 1e-6,
            'Totals changed between phases')
    return auth


def audit(stage):
    path = WORK / stage
    # environment() mutates DATABASE_URL. Never load credentials while another
    # coroutine may be settling its request on the phase-local database.
    with factory("sqlite:///" + MASTER.as_posix())[1]() as db:
        verify_grant(db, budget(db).payload, stage, active=True)
    with factory(url(stage))[1]() as db:
        charges = [r.payload for r in db.scalars(select(Record).where(Record.kind == 'cost'))]
        return check_child(budget(db).payload, charges, read(path/'allocation.json'), True)


def allocate(stage):
    cap = CAPS[stage]
    path = WORK / stage
    old.previous.private_key()
    old.previous.check_balance(cap)
    with old.sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        ledger = budget(db)
        b = ledger.payload
        require(b['approved'] and b['reserved_cny'] + PROTECTED <= b['limit_cny']
                and not path.exists(), 'No allocation')
        if stage == 'baseline':
            check_previous(db, b)
            auth = dict(id=TASK, task_cap_cny=LIMIT, additional_cny=LIMIT, phases=CAPS,
                        previous_limit_cny=b['limit_cny'], spent_at_start=b['reserved_cny'],
                        authorized_at=datetime.now(timezone.utc).isoformat(),
                        scope='Flash development rehearsals only. Independent 45 CNY protected.')
            WORK.mkdir(exist_ok=False)
            write(AUTH, auth)
            b = dict(b, limit_cny=b['limit_cny'] + LIMIT, authorizations=[*b['authorizations'], auth])
        else:
            auth = verify_grant(db, b, stage, active=False)
        path.mkdir(exist_ok=False)
        hold = put(db, 'cost', dict(model=TASK, status='reserved', reserved_cny=cap, phase=stage))
        info = dict(master_reservation_id=hold.id, master_start_cny=b['reserved_cny'], amount_cny=cap,
                    phase=stage, authorization=AUTH.name, scope=auth['scope'])
        ledger.payload = dict(b, reserved_cny=b['reserved_cny'] + cap)
        write(path/'allocation.json', info)
        db.commit()
    engine, child = factory(url(stage))
    Base.metadata.create_all(engine)
    with child.begin() as db:
        put(db, 'budget', dict(approved=True, limit_cny=cap, reserved_cny=0, authorizations=[info]),
            id='model-budget')
    print('Allocated', stage, cap, 'with cumulative start', info['master_start_cny'])
    audit(stage)


def close(stage, reason):
    expected = audit(stage)
    receipt = old.settle(WORK/stage, MASTER, reason=reason)
    require(equal(receipt['cost_and_reservations_cny'], expected), 'Settlement validation failed')
    print(receipt)
