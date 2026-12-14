"""Bounded Flash replays. Never use the active channel or share an earlier reservation."""
import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from beta.db import Base,Record,factory,put
from beta.catalog_release import compile_catalog_release
from scripts.practice_review_20261214 import (
    BASE, MASTER, PRIOR, REFERENCE, candidate, evidence, existing, freeze_rehearsal,
    read, sessions, settle, simulated_receipt, write,
)

KEY='reply-scope-20261214'
AUTH=MASTER.parent/(KEY+'.json')
START=724.75479672
BATCHES={'calibration':10, 'repeat':15, 'heldout':25}
# Only recheck the two affected tapes within unspent calibration funds.
# This is a sublimit, not another authorization or release of held-out cases.
VERIFY_CAP=5
ROOT=BASE/KEY
CASES={1535,1674,870,1908,940000,910000,920003,930003,910011,900006,900007}


def batch_cap(batch):
    return VERIFY_CAP if batch=='verify' else BATCHES[batch]


def reserve(batch):
    folder=ROOT/batch
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(Record,'model-budget')
        b=row.payload
        amount=batch_cap(batch)
        expected=START
        for phase in BATCHES:
            if phase==batch or (batch=='verify' and phase=='heldout'):
                break
            prior=ROOT/phase
            paid=read(prior/'settlement.json')['cost_and_reservations_cny']
            old=db.get(Record,read(prior/'allocation.json')['master_reservation_id']).payload
            review=read(prior/'review.json')
            targeted=(batch in ('repeat','verify') and review.get('targeted_repair') is True)
            if batch=='verify' and phase=='calibration' and paid+amount>BATCHES['calibration']:
                raise ValueError('No remaining calibration funds')
            if (old['status']!='settled_allocation' or old['model']!=KEY or old['charged_cny']!=paid
                    or old['child_ledger']!=str(prior/'replays.db') or not 0<=paid<=BATCHES[phase]
                    or not review.get('evidence') or (not targeted and review.get('expand') is not True)):
                raise ValueError('Prior review or settlement required')
            expected+=paid
        if (not b['approved'] or abs(b['reserved_cny']-expected)>1e-6
                or expected+amount>START+50 or sum(BATCHES.values())!=50):
            raise ValueError('Check cumulative budget')
        auths=[a for a in b['authorizations'] if a['id']==KEY]
        if not auths:
            if batch!='calibration' or AUTH.exists():
                raise ValueError('Reconcile grant')
            auth=dict(id=KEY,task_cap_cny=50,additional_cny=50,spent_at_start=START,phases=BATCHES,
                      authorized_at=datetime.now(timezone.utc).isoformat(),previous_limit_cny=b['limit_cny'],
                      scope='Flash quality, offline, independent 50 CNY cap. No carryover.')
            b=dict(b,limit_cny=b['limit_cny']+50,authorizations=[*b['authorizations'],auth])
            write(AUTH,auth)
        elif auths!=[read(AUTH)] or auths[0]['phases']!=BATCHES or auths[0]['task_cap_cny']!=50:
            raise ValueError('Authorization mismatch')
        if expected+amount>b['limit_cny']:
            raise ValueError('Insufficient cumulative budget')
        folder.mkdir(parents=True,exist_ok=False)
        allocation=put(db,'cost',dict(model=KEY,status='reserved',reserved_cny=amount,phase=batch))
        info=dict(master_reservation_id=allocation.id,master_start_cny=b['reserved_cny'],
                  amount_cny=amount,authorization=AUTH.name,scope='Private replays only')
        row.payload=dict(b,reserved_cny=b['reserved_cny']+amount)
        write(folder/'allocation.json',info)
        db.commit()
    eng,child=factory('sqlite:///'+(folder/'replays.db').as_posix())
    Base.metadata.create_all(eng)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=amount,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()


def run(a):
    folder=ROOT/a.batch
    amount=batch_cap(a.batch)
    if a.action=='settle':
        print(settle(folder,MASTER,reason='Rehearsal closed; keep uncertain requests reserved'))
        return
    if not a.label.isalnum() or a.label=='transcript' or not a.ids or not set(map(int,a.ids))<=CASES:
        raise ValueError('Select reviewed cases')
    if a.batch=='repeat' and not set(map(int,a.ids))<={1674,870,1535,940000,1908,910000}:
        raise ValueError('Only repeat the calibration cases')
    if a.batch=='verify' and (a.label not in ('trial','timer') or a.repeat!=1 or not set(map(int,a.ids))<={1674,940000}):
        raise ValueError('Only verify the two affected conversations')
    if a.label=='timer' and (a.batch!='verify' or a.action!='repair' or a.ids!=['940000']):
        raise ValueError('Only the scheduled follow-up regression')
    if a.action in ('start','repair'):
        examples=evidence()
        snap=candidate()
        if a.batch in ('repeat','verify'):
            # Timing diagnostic for slow multi-tool turns only. Retain the
            # original timeout and report any turn exceeding 90s separately.
            snap['config']['policy']['timeout_seconds']=150
            snap=compile_catalog_release(snap['config'],snap['catalog'],trial=True)
        cases=simulated_receipt([c for c in read(PRIOR/'cases.json') if c['source_conversation_id'] in CASES])
        if len(cases)!=len(CASES) or any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') for c in cases):
            raise ValueError('Check tapes')
        if a.action=='repair' and a.label=='timer':
            prior=read(folder/'trial/manifest.json')
            path=Path('beta/advisor_context.py')
            import hashlib
            if (prior['digest']!=snap['digest'] or read(folder/'methods.json')!=examples
                    or prior['files'][str(path)]==hashlib.sha256(path.read_bytes()).hexdigest()):
                raise ValueError('Require updated context and identical release')
        elif a.action=='repair':
            prior,allowed={'revision':('trial',{1674,1535,870,940000}),
                           'confirmed':('revision',{1674,940000})}.get(a.label,('',set()))
            if (a.batch!='repeat' or not set(map(int,a.ids))<=allowed
                    or read(folder/'methods.json')!=examples
                    or read(folder/prior/'candidate.json')['digest']==snap['digest']):
                raise ValueError('Repair only the observed cases with an updated candidate')
        else:
            reserve(a.batch)
            write(folder/'methods.json',examples)
        freeze_rehearsal(folder,a.label,cases,snap,amount,AUTH,KEY,[
            Path(__file__).resolve(),Path(__file__).with_name('practice_review_20261214.py').resolve(),
            REFERENCE, PRIOR/'cases.json', folder/'methods.json'])
        write(folder/a.label/'candidate.json',snap)
    with sessions()() as db:
        b=db.get(Record,'model-budget').payload
        r=db.get(Record,read(folder/'allocation.json')['master_reservation_id']).payload
        if (read(AUTH) not in b['authorizations'] or r['status']!='reserved' or r['phase']!=a.batch
                or r['model']!=KEY or r['reserved_cny']!=amount):
            raise ValueError('Inactive grant')
    existing.CAPS[2]=amount
    opts=SimpleNamespace(ids=a.ids,stage=3,repeat=[a.repeat],version=a.label,observe_silence=True)
    asyncio.run(existing.execute(opts,folder/a.label,'sqlite:///'+(folder/'replays.db').as_posix()))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['start','resume','repair','settle'])
    cli.add_argument('batch',choices=[*BATCHES,'verify'])
    cli.add_argument('ids',nargs='*')
    cli.add_argument('--repeat',type=int,choices=(1,2,3),default=1)
    cli.add_argument('--label',default='trial')
    run(cli.parse_args())
