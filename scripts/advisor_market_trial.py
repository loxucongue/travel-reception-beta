"""Additional market-entry exercises. Same frozen Flash candidate and development ledger.

Run only after reviewing the development gate. Entry market and variant inputs
are experiments, never inferred customer identity or claims about actual ads.
"""
import argparse
import asyncio
from hashlib import sha256
import json
import os

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.customer_events import receive_customer
from beta.db import Base, Job, Record, uid, put
from beta.domain import TripNeeds
from beta.evaluation_checkpoint import collect_turn
from beta.providers import Provider
from scripts.advisor_trial_20261216 import FOLDER as LEGACY
from scripts.advisor_transfer_recover import INTERRUPTED, recovered
from scripts.advisor_transfer_trial import runner, FOLDER, DIGEST, CAP, URL, read, write

DIRECTORY = FOLDER/'market'
SOURCES = {1276:'68b97355ff4e387c250105f330e8d6a40bda09d2aaeb94917ad9782876d5ae78',
           1535:'a14936485da619d16e12c9e8858f5d86fba04fa8d2c77552073d05b37ccf1f55'}
FARE = '2027年3月上旬，林芝進拉薩出不上珠峰的8日行程，兩位成人，中文拼團團費多少？'
DESIGNED = {'fare':FARE, 'only':FARE+'只想知道價格，先不用照片和行程介紹。',
            'spring':'明年四月初想去西藏看看桃花，9天或11天都可以，想先看看行程。',
            'short':'2027年四月初想去西藏看桃花，最多九天，不想去珠峰，請給我行程。'}


def inputs(key):
    if key in DESIGNED:
        return [(DESIGNED[key],'2026-12-16T01:00:00+00:00')]
    cid=int(key)
    case,=[c for c in read(LEGACY/'trial/manifest.json')['cases'] if c['source_conversation_id']==cid]
    if (case['held_out'] or case['privacy_review']!='reviewed' or case['mode']!='sales'
            or sha256(json.dumps(case,ensure_ascii=False,sort_keys=True).encode()).hexdigest()!=SOURCES[cid]):
        raise ValueError('Check approved development tape')
    return list(zip(case['turns'],case['turn_times'],strict=True))


async def exercise(key,stage,snapshot):
    folder=DIRECTORY/key
    turns=inputs(key)
    folder.mkdir(parents=True,exist_ok=False)
    engine=create_engine('sqlite:///:memory:')
    Base.metadata.create_all(engine)
    sessions=sessionmaker(engine,expire_on_commit=False)
    with sessions.begin() as db:
        put(db,'release',snapshot,id='r')
        put(db,'trip',TripNeeds(customer_id='offline').model_dump(mode='json'),id='t')
        put(db,'session',dict(release_id='r',mode='sales',market='tw',trip_id='t',evaluation=True),id='offline')
    result=dict(digest=DIGEST,key=key,mode='sales',market='tw',designed=key in DESIGNED,
                source_sha256=SOURCES.get(int(key)) if key.isnumeric() else None,dialogue=[])
    try:
        for i,(guest_text,stamp) in enumerate(turns,1):
            requests=[]
            def observe(body):
                if os.environ['DATABASE_URL']!=URL:
                    raise ValueError('Isolated ledger only')
                if 'entry_market_style' not in body['messages'][0]['content']:
                    raise ValueError('Missing market style')
                requests.append(stage.audit_request(body,snapshot))
                write(folder/f'wire-{i}-{len(requests)}.json',dict(body=body))
            with frozen_business_time(stamp):
                jid=uid()
                with sessions.begin() as db:
                    session=db.get(Record,'offline')
                    receive_customer(db,session,guest_text,stamp)
                    db.add(Job(id=jid,kind='reception',owner='offline',status='running',
                               payload={'revision':session.revision},dedup_key=jid))
                await reception(sessions,jid,provider_factory=lambda profile:Provider(profile,request_observer=observe))
                with sessions() as db:
                    row=collect_turn(db,jid,'offline',guest_text)
                    if row['metrics'].get('sent') or any(t['result'].get('sent') or
                            t['result'].get('delivery_confirmed') for t in row['tool_evidence']):
                        raise ValueError('Unsafe action')
                    row.update(source_turn=i,business_time=stamp,requests=requests)
                    result['dialogue'].append(row)
                    write(folder/f'turn-{i}.json',row)
                    print(key,i,row['job_status'],len(requests),flush=True)
                    if row['job_status']!='completed':
                        raise ValueError('Review incomplete development turn')
        write(folder/'result.json',result)
    finally:
        engine.dispose()


async def main(keys):
    stage=runner()
    snapshot,b=stage.authorize()
    stage.gate()
    if b['limit_cny']!=CAP or snapshot['digest']!=DIGEST:
        raise ValueError('No approved post-calibration session')
    audited = [read(recovered() if cid==INTERRUPTED else stage.TRIAL/'D'/f'{cid}-B-1.json')
               for cid in stage.TAPES]
    if any(not x.get('customer_tape_complete') or x.get('failure') or not x.get('tail') for x in audited):
        raise ValueError('Primary lifecycle suite has priority')
    for key in keys:
        if stage.spent()>CAP-0.85:
            print('Insufficient development headroom for another exercise')
            return
        await exercise(key,stage,snapshot)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('keys',nargs='+',choices=[*map(str,SOURCES),*DESIGNED])
    asyncio.run(main(parser.parse_args().keys))
