"""Offline replay of approved development inputs and recorded state/calculation calls.

No worker, chat provider or channel is started. The original answers are not
rewritten. For a chronological comparison, keep earlier interrupted inputs too.
"""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile

from sqlalchemy import select

from beta.business_clock import frozen_business_time
from beta.catalog_execution import CatalogExecutor
from beta.db import Base, Job, Record, factory, put
from beta.prepared_fares import fare_choice
from beta.replay_timing import timestamp
from beta.timing_evidence import timing_review
from scripts.sales_decision_trial import CONTROL, ROOT, TRIAL, build, read
from scripts.timed_rehearsal import arrivals, enqueue, new_session


CALLS = {'update_trip','update_communication','calculate_dates','read_catalog','quote'}


def offline(event, args):
    if event == 'socket.connect':
        raise RuntimeError('Offline replay does not permit connections')


def replay_one(db, archive, snap, rid, case, tape, recorded):
    events = arrivals(case, tape)
    if (not recorded['customer_tape_complete'] or recorded['digest'] != CONTROL
            or recorded['case']['id'] != case['id'] or recorded['case']['turns'] != case['turns']):
        raise ValueError('Replay tape and approved source do not match')
    sid, _, _ = new_session(db, case, rid, 'offline')
    log = recorded['arrival_log']
    if len(log) != len(events):
        raise ValueError('Incomplete customer tape')
    turns = [row for row in recorded['dialogue'] if row.get('source_turn')]
    if len(turns) != len(case['turns']):
        raise ValueError('Incomplete turn sequence')
    by_job = {part['job_id']:part for turn in turns for part in [*turn.get('interrupted', []),turn]}
    session = db.get(Record, sid)
    mapping = {}
    results = []
    for ev, prior in zip(events, log, strict=True):
        row = by_job[prior['job_id']]
        n = ev['source_turn']
        if row['source_turn'] != n or prior['index'] != ev['index']:
            raise ValueError('Arrival mismatch')
        original = archive.execute(
            "select m.id,m.payload from jobs j join records m on m.id=json_extract(j.payload,'$.message_id') "
            "where j.id=? and j.owner=? and m.owner=j.owner and m.kind='message'",
            (prior['job_id'],recorded['session_id'])).fetchone()
        if not original or json.loads(original[1])['content'] != ev['input']:
            raise ValueError('Changed event')
        if ev['part_index'] == 1:
            results.append(dict(turn=n, events=0, calls=[]))
        item=results[-1]
        item['events'] += 1
        with frozen_business_time(timestamp(ev['timestamp'])):
            job = db.get(Job,enqueue(db,sid,ev))
            job.status='running'
            mapping[original[0]]=job.payload['message_id']
            ex = CatalogExecutor(db,session,snap,session.revision,job.id)
            for idx,call in enumerate(row['tool_evidence']):
                name=call['name']
                if name not in CALLS:
                    continue
                arg=call['arguments']
                entry=dict(part=ev['part_index'], action=name, before=call['result'].get('status'))
                item['calls'].append(entry)
                if not isinstance(arg,dict):
                    entry.update(status='unparsed',reason='non_object_arguments')
                    continue
                args={key:mapping.get(value,value) if key in ('source_id','replaces_event_id') else value
                      for key,value in arg.items()}
                key=f'{job.id}:0:{idx}'
                try:
                    outcome=ex.execute(name,args,key)
                except ValueError:
                    if entry['before'] != 'invalid_arguments':
                        raise
                    outcome={'status':'invalid_arguments','reason':'invalid_source_arguments'}
                entry.update(status=outcome['status'])
                if outcome.get('reason'):
                    entry['reason']=outcome['reason']
                if name=='quote':
                    entry.update(kind=outcome.get('quote_kind'),product=args.get('product_id'),
                                 basis=outcome.get('party_context',{}).get('time_basis',{}).get('kind'))
                if name=='update_trip':
                    entry['field']=args.get('field')
                if name in ('read_catalog','update_trip'):
                    choice=fare_choice(db,session,snap,name,args,outcome,{},job_id=job.id,call_id=key)
                    if choice:
                        view=choice['fare_choice']
                        entry['prepared']=view['product_id']
                        entry['price_status']=view['status']
                        entry['can_show']=bool(view.get('use_if_relevant'))
                if outcome.get('reason')=='tour_start_not_supported':
                    # A deliberate reference comparison may remain valid even
                    # when the same dates cannot be assigned to this trip.
                    alternate=ex.execute('quote',{**args,'query_scope':'reference'},key+':comparison')
                    entry['separate_comparison']=alternate.get('status')
                    if alternate.get('party_context',{}).get('customer_pricing'):
                        raise ValueError('Reference presented as a customer fare')
            trip=db.get(Record,session.payload['trip_id'])
            review=timing_review(db,session,trip)
            item['dates']=len(trip.payload.get('dates', {}))
            item['timing']={k:len(v) for k,v in review.items() if k!='scope'}
            job.status='completed'
    return results


def run(*, advisor=False):
    base = TRIAL / 'flash' / 'ten19g'
    frozen = base / 'frozen' / 'D'
    manifest=read(frozen/'manifest.json')
    raw=read(ROOT/'private/ten19/input/messages.json')
    if advisor:
        from scripts.sales_decision_trial import build_advisor_trial
        snap=build_advisor_trial()
    else:
        snap=build('three')
    if not snap['trial_only'] or manifest['digest']!=CONTROL:
        raise ValueError('Expected a frozen development release')
    data={'source':CONTROL,'candidate':snap['digest'],'cases':{}}
    with tempfile.TemporaryDirectory() as home:
        engine,ss=factory('sqlite:///'+(Path(home)/'local.db').as_posix())
        archive=sqlite3.connect((base/'replays.db').as_uri()+'?mode=ro',uri=True)
        try:
            Base.metadata.create_all(engine)
            with ss.begin() as db:
                rid=put(db,'release',snap,owner='evaluation').id
                for case in manifest['cases']:
                    cid=str(case['source_conversation_id'])
                    rows=replay_one(db,archive,snap,rid,case,raw[cid],read(frozen/f'{cid}-B-1.json'))
                    data['cases'][cid]=rows
                if db.scalar(select(Record.id).where(Record.kind=='cost')):
                    raise ValueError('Unexpected cost')
        finally:
            archive.close()
            engine.dispose()
    dest=ROOT/'private/ten19'/('four-evidence.json' if advisor else 'offline-evidence.json')
    dest.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
    print('offline',len(data['cases']),sum(map(len,data['cases'].values())),snap['digest'][:12])


if __name__=='__main__':
    os.environ.update(PAID_MODELS_ENABLED='false',MODEL_PROFILES='{}')
    sys.addaudithook(offline)
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--advisor',action='store_true')
    run(advisor=parser.parse_args().advisor)
