"""Private Flash rehearsals. Independent grant and one-use phase allocations."""
import argparse
import asyncio
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace

from sqlalchemy import text
from beta.db import Base, Record, factory, put
from scripts.advisor_comparison_20261215 import (
    SOCIAL, MASTER, build, check_balance, evidence, existing, freeze_rehearsal,
    read, sessions, settle, write,
)

KEY='sales-acceptance-20261215'
ROOT=MASTER.parent/KEY
AUTH=MASTER.parent/(KEY+'.json')
START=770.46153516
CAPS={'pair':8,'sales':12,'risk':15,'accept':45}


def reserve(stage):
    folder=ROOT/stage
    cap=CAPS[stage]
    with sessions()() as db:
        db.execute(text('BEGIN IMMEDIATE'))
        row=db.get(Record,'model-budget')
        budget=row.payload
        expected=START
        for prev in CAPS:
            if prev==stage:
                break
            p=ROOT/prev
            charged=read(p/'settlement.json')['cost_and_reservations_cny']
            hold=db.get(Record,read(p/'allocation.json')['master_reservation_id']).payload
            review=read(p/'review.json')
            if (hold['status']!='settled_allocation' or hold['model']!=KEY or hold['phase']!=prev
                    or hold['charged_cny']!=charged or not 0<=charged<=CAPS[prev]
                    or hold['child_ledger']!=str(p/'replays.db')
                    or review.get('next')!=list(CAPS)[list(CAPS).index(prev)+1] or not review.get('evidence')):
                raise ValueError('Check prior ledger or review')
            expected+=charged
        if (not budget['approved'] or abs(budget['reserved_cny']-expected)>1e-6
                or expected+cap>START+80 or sum(CAPS.values())!=80):
            raise ValueError('Unexpected spend or allocation')
        auths=[a for a in budget['authorizations'] if a['id']==KEY]
        if not auths:
            if stage!='pair' or AUTH.exists() or ROOT.exists():
                raise ValueError('Reconcile grant')
            auth=dict(id=KEY,task_cap_cny=80,additional_cny=80,spent_at_start=START,
                      phases=CAPS,authorized_at=datetime.now(timezone.utc).isoformat(),
                      previous_limit_cny=budget['limit_cny'],scope='Isolated Flash development and sales assessment')
            budget=dict(budget,limit_cny=budget['limit_cny']+80,authorizations=[*budget['authorizations'],auth])
            write(AUTH,auth)
        elif auths!=[read(AUTH)] or auths[0]['phases']!=CAPS or auths[0]['task_cap_cny']!=80:
            raise ValueError('Grant mismatch')
        if expected+cap>budget['limit_cny']:
            raise ValueError('Cumulative limit reached')
        folder.mkdir(parents=True,exist_ok=False)
        hold=put(db,'cost',dict(model=KEY,status='reserved',reserved_cny=cap,phase=stage))
        info=dict(master_reservation_id=hold.id,master_start_cny=budget['reserved_cny'],
                  amount_cny=cap,authorization=AUTH.name,scope='Reviewed offline tapes only')
        row.payload=dict(budget,reserved_cny=budget['reserved_cny']+cap)
        write(folder/'allocation.json',info)
        db.commit()
    engine,child=factory('sqlite:///'+(folder/'replays.db').as_posix())
    Base.metadata.create_all(engine)
    with child() as db:
        put(db,'budget',dict(approved=True,limit_cny=cap,reserved_cny=0,authorizations=[info]),id='model-budget')
        db.commit()


def run(stage):
    cap=CAPS[stage]
    folder=ROOT/stage
    if folder.exists():
        raise ValueError('Review existing evidence and allocation')
    baseline=read(SOCIAL/'trial/candidate.json')
    current=build()
    if (baseline['digest']!='da2858f5f53d0756b1d4aa2104afd1ee45eecd700b7c9097303a35cbb198a440'
            or current['model_spec']['model']!='deepseek-flash' or not current['trial_only']
            or any(current[k]!=baseline[k] for k in ('catalog','rules','model_spec'))):
        raise ValueError('Trial must use same frozen model, policies and business facts')
    from scripts import sales_scenarios_20261215 as scenarios
    source=SOCIAL/'trial/cases.json'
    extra=[Path(scenarios.__file__).resolve(),scenarios.HISTORY]
    if stage=='pair':
        cases=read(source)
        if {c['source_conversation_id'] for c in cases}!={1674,870,1535,910000,981501,981502}:
            raise ValueError('Unexpected pair set')
    elif stage=='sales':
        cases=scenarios.sales()
    elif stage=='risk':
        cases=(scenarios.risk()+scenarios.paired([1674,1535])+scenarios.history([1276])
               +[c for c in scenarios.sales() if c['source_conversation_id'] in (982001,982003)]
               +scenarios.long_tapes())
    else:
        raise ValueError('Independent set requires separate privacy review')
    ids=[str(c['source_conversation_id']) for c in cases]
    if (len(set(ids))!={'pair':6,'sales':13,'risk':15}[stage] or len(ids)!=len(set(ids))
            or any(c['privacy_review'] not in ('reviewed','synthetic_no_personal_data')
                   or c['held_out'] for c in cases)):
        raise ValueError('Unexpected sample or privacy status')
    references=evidence()
    check_balance(cap)
    reserve(stage)
    write(folder/'methods.json',references)
    freeze_rehearsal(folder,'trial',cases,current,cap,AUTH,KEY,[
        *extra,Path(__file__).resolve(),source,SOCIAL/'trial/candidate.json',folder/'methods.json'])
    write(folder/'trial/candidate.json',current)
    existing.CAPS[2]=cap
    groups=[(ids[6:11],[1]),(ids[:6],[1,2,3]),(ids[11:],[1])] if stage=='risk' else [(ids,[1])]
    async def rehearse():
        for selected,repeats in groups:
            opts=SimpleNamespace(ids=selected,stage=3,repeat=repeats,version='trial',observe_silence=True)
            await existing.execute(opts,folder/'trial','sqlite:///'+(folder/'replays.db').as_posix())
    asyncio.run(rehearse())
    print(settle(folder,MASTER,reason='One isolated comparison, review before next stage.'))


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('stage',choices=CAPS)
    run(parser.parse_args().stage)
