"""Sales coaching comparison on previously reviewed cases within the existing cap."""
import argparse
import asyncio
import os
import httpx
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy import text

from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.db import Base, Record, factory, put
from scripts.advisor_service_pack_20261215 import BASE_DIGEST, enrich
from scripts.reply_scope_trial import (ROOT, AUTH, MASTER, KEY, START, candidate,
    evidence, existing, freeze_rehearsal, read, sessions, settle, write)

WORK=ROOT/'advisor-20261215'
RETRY=ROOT/'advisor-20261215-retest'
FOCUS=ROOT/'advisor-20261215-closing'
NODES=ROOT/'advisor-20261215-isolated'
RHYTHM=ROOT/'advisor-20261215-rhythm'
LEAN=ROOT/'advisor-20261215-lean'
DESK=ROOT/'advisor-20261215-desk'
CONTINUE=ROOT/'advisor-20261215-continue'
RECHECK=ROOT/'advisor-20261215-recheck'
SOCIAL=ROOT/'advisor-20261215-social'
PARENT=ROOT/'verify/trial'
CAP=8
CASES=(1674,870,1535,910000)


def build():
    prev=read(PARENT/'candidate.json')
    if prev['digest']!=BASE_DIGEST or digest({k:v for k,v in prev.items() if k!='digest'})!=BASE_DIGEST:
        raise ValueError('Review baseline')
    config=candidate()['config']
    config['policy']['timeout_seconds']=prev['config']['policy']['timeout_seconds']
    trial=compile_catalog_release(config,enrich(prev['catalog']),trial=True)
    if (not trial['trial_only'] or trial['model_spec']['model']!='deepseek-flash'
            or trial['model_spec']!=prev['model_spec'] or trial['rules']!=prev['rules']
            or any(config[k]!=v for k,v in prev['config'].items() if k not in ('skills','scoped_methods'))):
        raise ValueError('Unexpected settings')
    return trial


def retry_cap():
    # A single interrupted batch only. Never retry a partial conversation or
    # reclaim any unresolved reservation after a provider rejection.
    for case in CASES:
        attempt=read(WORK/f'trial/D/{case}-B-1.json')
        if attempt['dialogue'] or attempt.get('failure')!='ModelUnavailable: Model HTTP 402':
            raise ValueError('Only an empty HTTP 402 batch can be retried')
    previous=read(WORK/'settlement.json')['cost_and_reservations_cny']
    if not 0<=previous<=1:
        raise ValueError('Retry would exceed original sublimit')
    return CAP-1


def focus_cap():
    prior=sum(read(p/'settlement.json')['cost_and_reservations_cny'] for p in (WORK,RETRY))
    tape=read(RETRY/'trial/D/1674-B-1.json')
    if not 0<=prior<=CAP-2.8 or not tape.get('customer_tape_complete') or tape.get('failure'):
        raise ValueError('Check remaining coaching sublimit and comparison')
    return 2.8


def reserve(folder,cap):
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(Record,'model-budget')
        b=row.payload
        expected=START
        prior=['calibration','repeat','verify']
        if folder in (DESK,CONTINUE,RECHECK,SOCIAL):
            prior.extend(p.name for p in (WORK,RETRY,FOCUS,NODES,RHYTHM,LEAN))
            if folder in (CONTINUE,RECHECK,SOCIAL):
                prior.append(DESK.name)
            if folder in (RECHECK,SOCIAL):
                prior.append(CONTINUE.name)
            if folder==SOCIAL:
                prior.append(RECHECK.name)
            if cap!={RECHECK:6,SOCIAL:7.5}.get(folder,7):
                raise ValueError('Targeted desk review limit')
        elif folder in (NODES,RHYTHM,LEAN):
            prior.extend([WORK.name,RETRY.name,FOCUS.name])
            if folder in (RHYTHM,LEAN):
                prior.append(NODES.name)
            if folder==LEAN:
                prior.append(RHYTHM.name)
            if cap!={NODES:1.1,RHYTHM:1,LEAN:0.85}[folder] or sum(read(ROOT/p/'settlement.json')['cost_and_reservations_cny']
                               for p in prior[3:])+cap>CAP:
                raise ValueError('Review isolated node budget')
        elif folder==FOCUS:
            if cap!=focus_cap():
                raise ValueError('Check remaining coaching cap')
            prior.extend([WORK.name,RETRY.name])
        elif folder==RETRY:
            if cap!=retry_cap():
                raise ValueError('Check retry cap')
            prior.append(WORK.name)
        elif folder!=WORK or cap!=CAP:
            raise ValueError('Invalid rehearsal')
        for name in prior:
            path=ROOT/name
            closed=db.get(Record,read(path/'allocation.json')['master_reservation_id']).payload
            cost=read(path/'settlement.json')['cost_and_reservations_cny']
            if (closed['status']!='settled_allocation' or closed['model']!=KEY
                    or closed['charged_cny']!=cost or closed['child_ledger']!=str(path/'replays.db')):
                raise ValueError('Unsettled')
            expected+=cost
        auth=read(AUTH)
        used=b['reserved_cny']
        if (not b['approved'] or auth not in b['authorizations'] or auth['task_cap_cny']!=50
                or abs(used-expected)>1e-6 or used+cap>min(START+50,b['limit_cny'])):
            raise ValueError('Review existing allocation')
        folder.mkdir(exist_ok=False)
        hold=put(db,'cost',dict(model=KEY,status='reserved',reserved_cny=cap,phase=folder.name))
        info=dict(master_reservation_id=hold.id,master_start_cny=used,amount_cny=cap,
                  authorization=AUTH.name,scope='Reviewed tapes and synthetic desk checks only, no held-out expansion')
        row.payload=dict(b,reserved_cny=used+cap)
        write(folder/'allocation.json',info)
        db.commit()
    engine,child=factory('sqlite:///'+(folder/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=cap,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()


def check_balance(cap):
    from scripts.rehearsal_environment import environment
    environment()
    response=httpx.get('https://api.deepseek.com/user/balance',timeout=10,
        headers={'Authorization':'Bearer '+os.environ['BETA_TEST_MODEL_KEY']})
    response.raise_for_status()
    report=response.json()
    balance=next(float(row['total_balance']) for row in report['balance_infos'] if row['currency']=='CNY')
    if not report['is_available'] or balance<cap:
        raise ValueError(f'Provider balance {balance:.2f} CNY below {cap} CNY. No reservation made.')


def run(retry=False,focus=False,desk=False,continuation=False):
    folder,cap=(RETRY,retry_cap()) if retry else (WORK,CAP)
    selected=CASES
    if focus:
        folder,cap,selected=FOCUS,focus_cap(),(1674,)
    if desk:
        folder,cap=DESK,7
    if continuation:
        folder,cap=CONTINUE,7
        if any(not read(DESK/f'trial/D/{case}-B-1.json').get('customer_tape_complete') for case in CASES):
            raise ValueError('First desk replay incomplete')
    if folder.exists():
        raise ValueError('Previous results exist')
    snap=build()
    if continuation:
        before=read(DESK/'trial/candidate.json')
        if before['catalog']!=snap['catalog'] or before['digest']==snap['digest']:
            raise ValueError('Require same catalogue and changed candidate')
    cases=[c for c in read(PARENT/'cases.json') if c['source_conversation_id'] in selected]
    if {c['source_conversation_id'] for c in cases}!=set(selected) or len(cases)!=len(selected) or any(c.get('held_out') or c['privacy_review'] not in (
            'reviewed','synthetic_no_personal_data') for c in cases):
        raise ValueError('Unreviewed tape')
    methods=evidence()
    check_balance(cap)
    reserve(folder,cap)
    write(folder/'methods.json',methods)
    freeze_rehearsal(folder,'trial',cases,snap,cap,AUTH,KEY,[Path(__file__).resolve(),
        Path(__file__).with_name('advisor_service_pack_20261215.py').resolve(),PARENT/'cases.json',
        PARENT/'candidate.json',folder/'methods.json'])
    write(folder/'trial/candidate.json',snap)
    existing.CAPS[2]=cap
    opts=SimpleNamespace(ids=list(map(str,selected)),stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,folder/'trial','sqlite:///'+(folder/'replays.db').as_posix()))
    print(settle(folder,MASTER,reason='Targeted comparison only. No authorization to expand.'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    group=parser.add_mutually_exclusive_group()
    group.add_argument('--retry',action='store_true')
    group.add_argument('--focus',action='store_true')
    group.add_argument('--desk',action='store_true')
    group.add_argument('--continuation',action='store_true')
    run(**vars(parser.parse_args()))
