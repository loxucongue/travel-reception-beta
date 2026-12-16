"""Ten previously reviewed conversations. One additional CNY 12 grant, not the blind set."""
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
    MASTER, KEY as PREVIOUS, ROOT as PRIOR, AUTH as PREV_AUTH, START as PRIOR_START,
    check_balance, existing, freeze_rehearsal, read, sessions, settle, write)
from scripts.tibet_advisor_20261216 import OUT, AUDIT, METHOD, BASE, build

TASK='tibet-practice-20261216'
AUTH=MASTER.parent/(TASK+'.json')
CAP=12
FOLDER=OUT/'flash'
TAPES=[('pair',870),('repair',1535),('risk',1979),('sales',1658),('sales',1908),
       ('sales',1468),('risk',379),('sales',1594),('sales',1781),('risk',1276)]
PIN='cb84fdb7231d19d3e777c2c04bdb85c991a5192b017001e44559d89e3e548ab5'


def prepare():
    sources=[PRIOR/s/f'trial/D/{cid}-B-1.json' for s,cid in TAPES]
    cases=[read(p)['case'] for p in sources]
    if hashlib.sha256(json.dumps(cases,sort_keys=True,ensure_ascii=False).encode()).hexdigest()!=PIN or any(
            c['held_out'] or c['privacy_review']!='reviewed' or c['source_conversation_id']!=cid or
            len(c['turns'])!=len(c['turn_times']) for c,(_,cid) in zip(cases,TAPES,strict=True)):
        raise ValueError('Recheck inputs, privacy and chronology')
    current=build()
    if current!=read(OUT/'candidate.json'):
        raise ValueError('Review the candidate before freezing it')
    check_balance(CAP)
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master=db.get(Record,'model-budget')
        b=master.payload
        if (not b['approved'] or AUTH.exists() or FOLDER.exists() or read(PREV_AUTH) not in b['authorizations']
                or any(a.get('id')==TASK for a in b['authorizations'])):
            raise ValueError('Check grant and prior attempts')
        total=0
        for phase in ('pair','sales','risk','repair','language'):
            p=PRIOR/phase
            charge=read(p/'settlement.json')['cost_and_reservations_cny']
            hold=db.get(Record,read(p/'allocation.json')['master_reservation_id']).payload
            if (hold['model']!=PREVIOUS or hold['phase']!=phase or hold['status']!='settled_allocation'
                    or charge!=hold['charged_cny'] or hold['child_ledger']!=str(p/'replays.db')):
                raise ValueError('Unsettled previous grant')
            total+=charge
        if abs(b['reserved_cny']-PRIOR_START-total)>1e-6 or total>35 or b['reserved_cny']+45>b['limit_cny']:
            raise ValueError('Preserve blind and outstanding reservations')
        auth=dict(id=TASK,task_cap_cny=CAP,additional_cny=CAP,spent_at_start=b['reserved_cny'],
                  authorized_at=datetime.now(timezone.utc).isoformat(),previous_limit_cny=b['limit_cny'],
                  scope='Reviewed Flash development tapes only. Preserve the previous blind allocation.')
        FOLDER.mkdir(exist_ok=False)
        hold=put(db,'cost',dict(model=TASK,status='reserved',reserved_cny=CAP,phase='flash'))
        info=dict(master_reservation_id=hold.id,master_start_cny=b['reserved_cny'],amount_cny=CAP,
                  authorization=AUTH.name,scope=auth['scope'])
        master.payload=dict(b,limit_cny=b['limit_cny']+CAP,reserved_cny=b['reserved_cny']+CAP,
                            authorizations=[*b['authorizations'],auth])
        write(AUTH,auth)
        write(FOLDER/'allocation.json',info)
        db.commit()
    engine,child=factory('sqlite:///'+(FOLDER/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=CAP,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()
    scripts=Path(__file__).resolve().parent
    freeze_rehearsal(FOLDER,'trial',cases,current,CAP,AUTH,TASK,[
        *sources,BASE/'candidate.json',METHOD,AUDIT,OUT/'candidate.json',Path(__file__).resolve(),
        *(scripts/f'tibet_{s}_20261216.py' for s in ('advisor','intros','service_images','fare_review'))])
    write(FOLDER/'trial/candidate.json',current)


def run(ids):
    if (FOLDER/'settlement.json').exists() or not ids or any(i not in {c for _,c in TAPES} for i in ids):
        raise ValueError('Check allowed cases and ledger')
    if any((FOLDER/'trial/D'/f'{i}-B-1.json').exists() for i in ids):
        raise ValueError('Keep prior attempts and pending work')
    existing.CAPS[2]=CAP
    opts=SimpleNamespace(ids=list(map(str,ids)),stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,FOLDER/'trial','sqlite:///'+(FOLDER/'replays.db').as_posix()))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('action',choices=('prepare','run','settle'))
    parser.add_argument('ids',nargs='*',type=int)
    args=parser.parse_args()
    if args.action=='prepare':
        prepare()
    elif args.action=='run':
        run(args.ids)
    else:
        print(settle(FOLDER,MASTER,reason='Completed development review only. Keep incomplete evidence and unknown reservations.'))
