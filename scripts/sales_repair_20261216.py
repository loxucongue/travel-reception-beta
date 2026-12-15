"""Use only the unspent part of the original development allowance for one corrective pass."""
import asyncio
from pathlib import Path
from types import SimpleNamespace
from sqlalchemy import text

from beta.db import Base, Record, factory, put
from scripts.sales_gate_20261215 import (
    AUTH, CAPS, KEY, MASTER, ROOT, START, build, check_balance, existing, freeze_rehearsal,
    read,sessions,settle,write,
)
from scripts import sales_scenarios_20261215 as scenarios

CAP=1.60
OUT=ROOT/'language'


def reserve():
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        master=db.get(Record,'model-budget')
        ledger=master.payload
        if (not ledger['approved'] or read(AUTH) not in ledger['authorizations']
                or read(AUTH)['task_cap_cny']!=80 or OUT.exists() or (ROOT/'accept').exists()):
            raise ValueError('Review allocation')
        allocated=0
        for previous, ceiling in [('pair',CAPS['pair']),('sales',CAPS['sales']),('risk',CAPS['risk']),('repair',5)]:
            path=ROOT/previous
            statement=read(path/'settlement.json')
            allocation=read(path/'allocation.json')
            amount=statement['cost_and_reservations_cny']
            receipt=db.get(Record,allocation['master_reservation_id']).payload
            if (allocation['amount_cny']!=ceiling or not 0<=amount<=ceiling
                    or receipt['status']!='settled_allocation' or receipt['model']!=KEY
                    or receipt['phase']!=previous or receipt['charged_cny']!=amount
                    or receipt['child_ledger']!=str(path/'replays.db')):
                raise ValueError('Unsettled batch')
            allocated+=amount
        if (abs(ledger['reserved_cny']-START-allocated)>1e-6 or allocated+CAP>80-CAPS['accept']
                or ledger['reserved_cny']+CAP>ledger['limit_cny']):
            raise ValueError('Preserve independent evaluation allowance and all unknown costs')
        OUT.mkdir(exist_ok=False)
        hold=put(db,'cost',dict(model=KEY,status='reserved',reserved_cny=CAP,phase='language'))
        info=dict(master_reservation_id=hold.id,master_start_cny=ledger['reserved_cny'],
                  amount_cny=CAP,authorization=AUTH.name,scope='Same 35 CNY development envelope. One language follow-up check.')
        master.payload=dict(ledger,reserved_cny=ledger['reserved_cny']+CAP)
        write(OUT/'allocation.json',info)
        db.commit()
    engine,child=factory('sqlite:///'+(OUT/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=CAP,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()


def run():
    review=ROOT/'repair/review.json'
    verdict=read(review)
    if verdict.get('next')!='language' or not verdict.get('evidence'):
        raise ValueError('Review complete speech and action traces first')
    current=build()
    old=read(ROOT/'repair/trial/candidate.json')
    if (current['model_spec']['model']!='deepseek-flash' or not current['trial_only']
            or current['execution_contract']!='advisor-continuity-v16'
            or any(old[k]!=current[k] for k in ('model_spec','rules','catalog'))):
        raise ValueError('Unexpected repair scope')
    cases=[c for c in scenarios.risk() if c['source_conversation_id'] in (983004,983006)]
    frozen={c['source_conversation_id']:c for c in read(ROOT/'repair/trial/cases.json')}
    if len(cases)!=2 or any(frozen.get(c['source_conversation_id'])!=c or
            c['privacy_review'] not in ('reviewed','synthetic_no_personal_data') or c['held_out'] for c in cases):
        raise ValueError('Review protected inputs')
    check_balance(CAP)
    reserve()
    freeze_rehearsal(OUT,'trial',cases,current,CAP,AUTH,KEY,[
        Path(__file__).resolve(),Path(scenarios.__file__).resolve(),review])
    write(OUT/'trial/candidate.json',current)
    existing.CAPS[2]=CAP
    opts=SimpleNamespace(ids=[str(c['source_conversation_id']) for c in cases],stage=3,repeat=[1],version='trial',observe_silence=True)
    asyncio.run(existing.execute(opts,OUT/'trial','sqlite:///'+(OUT/'replays.db').as_posix()))
    print(settle(OUT,MASTER,reason='Separate repair evidence, not independent acceptance.'))


if __name__=='__main__':
    run()
