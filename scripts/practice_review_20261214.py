"""Limited repair recheck after pilot review. Does not approve or unlock expansion."""
import argparse
import asyncio
import hashlib
import os
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text

from beta.advisor_practice import EXAMPLES,build_practice
from beta.catalog_release import compile_catalog_release
from beta.config import digest
from beta.db import Base,Record,factory,put
from scripts.service_replay_20261214 import (
    AUTH,BASE,KEY,MASTER,PRIOR,START,check,existing,freeze_rehearsal,read,
    sessions,settle,simulated_receipt,write,
)


PARENT=BASE/'pilot'
PRECEDING=BASE/'delivery'
WORK=BASE/'connections'
REFERENCE=PARENT/'directdays/candidate.json'
CAP=8
CASES={870,1535,1674,1908,930003,940000,910000,920003,900006,900007,910011}


def evidence():
    source=MASTER.parent/'lifecycle-20261211/source-private.json'
    raw=read(source)
    conversations={s['id']:s['chatwoot_conversation_id'] for s in raw['conversations']}
    records={m['id']:m for m in raw['messages']}
    result=[]
    for cid,mid,method,style,lesson in EXAMPLES:
        message=records[mid]
        expected='inferred_human' if style=='推定人工示例' else 'ai'
        if (conversations[message['conversation_state_id']]!=cid or message['private']
                or message['attribution']!=expected or not message['content']):
            raise ValueError('Check example provenance')
        result.append(dict(conversation=cid,source_id=mid,attribution=expected,method=method,
            category=style,lesson=lesson,sha256=hashlib.sha256(message['content'].encode()).hexdigest()))
    return dict(source_hash=existing.trial.hash_file(source),examples=result)


def candidate():
    os.environ['MODEL_PROFILES']=(PARENT/'directdays/profiles.json').read_text('utf8')
    prior=read(REFERENCE)
    if (prior['digest']!='4774c1432ae1ecd610a6458d81d1d17e50aa41c42620b8eaf826e689c272a67a'
            or digest({k:v for k,v in prior.items() if k!='digest'})!=prior['digest']):
        raise ValueError('Unverified baseline')
    new=compile_catalog_release(build_practice(prior['config']),prior['catalog'],trial=True)
    if (prior['execution_contract'],new['execution_contract'])!=('advisor-continuity-v9','advisor-continuity-v11'):
        raise ValueError('Review desk and terminal action contract migration')
    for key in ('catalog','model_spec','rules'):
        if prior[key]!=new[key]:
            raise ValueError('Unexpected change in '+key)
    for key in prior['config'].keys()|new['config'].keys():
        if key not in ('skills','scoped_methods') and prior['config'].get(key)!=new['config'].get(key):
            raise ValueError('Unexpected config change in '+key)
    return new


def reserve():
    observed=evidence()
    candidate()
    if (BASE/'validation').exists():
        raise ValueError('Review current validation allocation')
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master=check(db)
        spent=0
        for path in (PARENT,BASE/'practice',PRECEDING):
            allocation=read(path/'allocation.json')
            previous=db.get(Record,allocation['master_reservation_id']).payload
            amount=read(path/'settlement.json')['cost_and_reservations_cny']
            if (read(path/'review.json')['expand'] is not False or
                    previous['status']!='settled_allocation' or previous['model']!=KEY or
                    previous['charged_cny']!=amount or not 0<=amount<=allocation['amount_cny'] or
                    previous['child_ledger']!=str(path/'replays.db')):
                raise ValueError('Reconcile closed allocation')
            spent+=amount
        used=master.payload['reserved_cny']
        if (abs(START+spent-used)>1e-6
                or CAP+spent>read(AUTH)['task_cap_cny'] or used+CAP>master.payload['limit_cny']):
            raise ValueError('Reconcile prior reservations')
        WORK.mkdir(exist_ok=False)
        row=put(db,'cost',dict(model=KEY,status='reserved',reserved_cny=CAP,phase=WORK.name))
        master.payload={**master.payload,'reserved_cny':used+CAP}
        allocation=dict(master_reservation_id=row.id,master_start_cny=used,amount_cny=CAP,
                        authorization=AUTH.name,scope='Existing balance, isolated repair only')
        write(WORK/'allocation.json',allocation)
        write(WORK/'methods.json',observed)
        db.commit()
    engine,child=factory('sqlite:///'+(WORK/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=CAP,reserved_cny=0,authorizations=[allocation]),id='model-budget')
        db.commit()


def freeze(label):
    snap=candidate()
    cases=simulated_receipt([c for c in read(PRIOR/'cases.json') if c['source_conversation_id'] in CASES])
    if (len(cases)!=len(CASES) or {c['source_conversation_id'] for c in cases}!=CASES
            or any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') for c in cases)):
        raise ValueError('Unreviewed case')
    freeze_rehearsal(WORK,label,cases,snap,CAP,AUTH,KEY,[
        Path(__file__).resolve(),Path(__file__).with_name('service_replay_20261214.py').resolve(),
        REFERENCE,PRIOR/'cases.json',WORK/'methods.json',PRECEDING/'settlement.json',PRECEDING/'review.json'])
    write(WORK/label/'candidate.json',snap)


def run(label,ids,repeat):
    with sessions()() as db:
        check(db)
        item=db.get(Record,read(WORK/'allocation.json')['master_reservation_id']).payload
        if (item['status']!='reserved' or item['model']!=KEY or item['phase']!=WORK.name
                or item['reserved_cny']!=CAP):
            raise ValueError('No active practice reservation')
    if not ids or not set(map(int,ids))<=CASES:
        raise ValueError('Select reviewed practice cases')
    existing.CAPS[2]=CAP
    args=SimpleNamespace(ids=ids,stage=3,repeat=[repeat],version=label,observe_silence=True)
    asyncio.run(existing.execute(args,WORK/label,'sqlite:///'+(WORK/'replays.db').as_posix()))


if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('action',choices=['reserve','freeze','run','settle'])
    cli.add_argument('ids',nargs='*')
    cli.add_argument('--label',default='consult')
    cli.add_argument('--repeat',type=int,choices=(1,2,3),default=1)
    a=cli.parse_args()
    if not a.label.isalnum() or a.label=='transcript':
        raise ValueError('Invalid label')
    if a.action=='reserve':reserve()
    if a.action=='freeze':freeze(a.label)
    if a.action=='run':run(a.label,a.ids,a.repeat)
    if a.action=='settle':print(settle(WORK,MASTER,reason='Practice review closed; retain unconfirmed charges'))
