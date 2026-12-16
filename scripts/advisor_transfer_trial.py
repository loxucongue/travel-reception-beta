"""Offline Flash development. One explicit grant, no holdout, no production adapters."""
import argparse
import asyncio
from datetime import datetime, timezone
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path

from sqlalchemy import text
from beta.db import Base, Record, factory, put
from scripts.advisor_transfer import WORK, SOURCE, TIBET, FIELD, GENERAL, LINKS, build, read
from scripts import advisor_coaching_trial as previous, advisor_focus_trial as followup
from scripts.advisor_dialogue_nodes import REVIEWED, REVIEWED_PAIRS
from scripts.advisor_trial_20261216 import freeze_rehearsal, MASTER, sessions, write, settle

TASK = WORK.name
CAP, FIRST = 15, 3
FOLDER = WORK/'flash'
TRIAL = FOLDER/'trial'
AUTH = MASTER.parent/(TASK+'.json')
URL = 'sqlite:///'+(FOLDER/'replays.db').as_posix()
DIGEST = '13a9fdfacd23ca9844fb38888739fe26c0dd5e244d95842bb2824f6257249966'
NODES = [(870,5,'original'),(870,3,'original'),(870,5,'declined'),(870,5,'invited'),
         (1658,2,'original'),(1979,4,'original')]
TAPES = {**previous.TAPES, **{int(p.stem.split('-')[0]):p for p in REVIEWED_PAIRS}}


def runner():
    # Reuse the pinned stage gates and request audit without mutating the closed run.
    spec = spec_from_file_location('transfer_stages', previous.__file__)
    stage = module_from_spec(spec)
    spec.loader.exec_module(stage)
    for key in ('TASK','CAP','FIRST','FOLDER','TRIAL','AUTH','URL','DIGEST','NODES','TAPES','build'):
        setattr(stage, key, globals()[key])
    return stage


def check_previous(db, budget):
    prev = read(previous.AUTH)
    used = 0.0
    for folder in (previous.FOLDER, followup.OUT):
        allocated = read(folder/'allocation.json')
        paid = read(folder/'settlement.json')
        hold = db.get(Record, allocated['master_reservation_id']).payload
        charge = paid['cost_and_reservations_cny']
        if (hold['model'] != prev['id'] or hold['status'] != 'settled_allocation'
                or hold['charged_cny'] != charge or hold['child_ledger'] != str(folder/'replays.db')
                or paid['unresolved_request_count'] or paid['authorization'] != previous.AUTH.name):
            raise ValueError('Unresolved prior reservation')
        used += charge
    if (not budget['approved'] or prev != budget['authorizations'][-1]
            or not 0 <= used <= prev['task_cap_cny']
            or abs(budget['reserved_cny'] - prev['spent_at_start'] - used)>1e-6
            or budget['reserved_cny']+45 > budget['limit_cny']
            or any(a['id']==TASK for a in budget['authorizations']) or AUTH.exists() or FOLDER.exists()):
        raise ValueError('Review cumulative ledger before allocating')


def prepare():
    snap = build()
    if snap['digest']!=DIGEST or not snap['trial_only'] or snap != read(WORK/'candidate.json'):
        raise ValueError('Candidate changed')
    cases = []
    for cid, path in TAPES.items():
        tape = read(path)
        c = tape['case']
        if (sha256(path.read_bytes()).hexdigest()!=REVIEWED_PAIRS.get(path, REVIEWED.get(path.stem))
                or not tape['customer_tape_complete'] or c['source_conversation_id']!=cid or c['held_out']
                or c['privacy_review']!='reviewed' or c!=read(previous.TAPES[cid])['case']):
            raise ValueError('Review source')
        cases.append(c)
    previous.private_key()
    previous.check_balance(CAP)
    if FOLDER.exists():
        # Revised calibration on the SAME child ledger. No second grant or reset.
        prior = read(FOLDER/'initial/trial/manifest.json')
        if (prior['digest']!='e05e8aab76c2a57ce5655ceb4a9e4c15f546150ae95c027b5bedd82cb52f3f5f'
                or read(FOLDER/'second/trial/manifest.json')['digest']!='1b1190bee9793d416517fc7cbb71ced52af5a8e1af4fe422184a01534b27f68f'
                or prior['cases']!=cases or read(AUTH)['task_cap_cny']!=CAP
                or (FOLDER/'settlement.json').exists() or (FOLDER/'trial').exists()):
            raise ValueError('Review archived calibration')
        with factory(URL)[1]() as db:
            b=db.get(Record,'model-budget').payload
            if not (b['approved'] and b['limit_cny']==FIRST and 0 < b['reserved_cny'] < FIRST):
                raise ValueError('Review remaining calibration')
        return freeze(snap,cases)
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        ledger = db.get(Record,'model-budget')
        b = ledger.payload
        check_previous(db,b)
        auth = dict(id=TASK, task_cap_cny=CAP, additional_cny=CAP, spent_at_start=b['reserved_cny'],
                    authorized_at=datetime.now(timezone.utc).isoformat(), previous_limit_cny=b['limit_cny'],
                    initial_cap_cny=FIRST, scope='Flash development, 3 before review, 15 total. 45 protected.')
        FOLDER.mkdir(parents=True,exist_ok=False)
        hold = put(db,'cost',dict(model=TASK,status='reserved',reserved_cny=CAP,phase='flash'))
        info = dict(master_reservation_id=hold.id, master_start_cny=b['reserved_cny'],
                    amount_cny=CAP, authorization=AUTH.name, scope=auth['scope'])
        ledger.payload = dict(b,limit_cny=b['limit_cny']+CAP,reserved_cny=b['reserved_cny']+CAP,
                              authorizations=[*b['authorizations'],auth])
        write(AUTH,auth)
        write(FOLDER/'allocation.json',info)
        db.commit()
    engine, child = factory(URL)
    Base.metadata.create_all(engine)
    with child.begin() as db:
        put(db,'budget',dict(approved=True,limit_cny=FIRST,reserved_cny=0,authorizations=[info]),id='model-budget')
    freeze(snap,cases)


def freeze(snap,cases):
    (FOLDER/'nodes').mkdir()
    source = Path(__file__).resolve()
    extras = [source,Path(previous.__file__),GENERAL,TIBET,FIELD,LINKS,SOURCE/'candidate.json',*TAPES.values()]
    extras.extend(source.parent/name for name in ('advisor_transfer.py','advisor_dialogue_check.py',
        'advisor_dialogue_nodes.py','tibet_trace_check_20261216.py','tibet_advisor_20261216.py'))
    freeze_rehearsal(FOLDER,'trial',cases,snap,CAP,AUTH,TASK,extras)
    write(TRIAL/'candidate.json',snap)


if __name__=='__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('action',choices=['prepare','nodes','unlock','continuous','settle'])
    parser.add_argument('indices',nargs='*',type=int)
    args = parser.parse_args()
    stage = runner()
    if args.action=='prepare':
        prepare()
    elif args.action=='nodes':
        asyncio.run(stage.nodes(args.indices))
    elif args.action=='unlock':
        stage.unlock()
    elif args.action=='continuous':
        stage.continuous(args.indices)
    else:
        print(settle(FOLDER,MASTER,reason='End of transfer review. Holdout untouched.'))
