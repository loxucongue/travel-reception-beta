"""Controlled method/context trial; real historical nodes, isolated ledgers.

No customer sends, no synthetic customer utterances, no model judge. Baseline
context bypass is confined to this experiment, never a production fallback.
"""
import argparse
import asyncio
from copy import deepcopy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from sqlalchemy import select
from beta.db import Base, Record, Job, put, uid, factory
from beta.domain import Customer, TripNeeds
from beta.catalog_release import compile_catalog_release
from beta.business_clock import frozen_business_time
from beta.customer_events import receive_customer
from beta.providers import Provider
from beta.evaluation_checkpoint import collect_turn
from scripts.rehearsal_environment import environment
from scripts.advisor_methods_20261211 import advisor_methods
from scripts.replay_integrity import historical_prefix, seed_history, assert_history_order, assert_wire_prefix

OUT=ROOT/'private/advisor-quality-20261211'
URL='sqlite:///'+(OUT/'replays.db').as_posix()
SOURCE=ROOT/'private/lifecycle-20261211/calibration/candidate-v3'
NODES=[(1495,4),(870,4),(1535,3),(959,2),(959,4),(1276,2),(1472,3),(1908,3)]


def read(p):return json.loads(p.read_text('utf8'))
def write(p,data):p.write_text(json.dumps(data,ensure_ascii=False,indent=2),'utf8')
def hash_file(p):return hashlib.sha256(p.read_bytes()).hexdigest()


def configure(ceiling=14):
    environment()
    profiles=read(OUT/'profiles.json')
    for value in profiles.values():value['cumulative_task_ceiling_cny']=ceiling
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    os.environ['DATABASE_URL']=URL
    return factory(URL)[1]


def freeze():
    if OUT.exists():raise ValueError('Preserve existing trial; inspect before resuming')
    auth=read(ROOT/'private/lifecycle-budget-20261211.json')
    receipt=read(ROOT/'private/lifecycle-20261211/calibration/settlement.json')
    if receipt['unresolved_request_count']:raise ValueError('Prior costs need settlement')
    master=environment()
    with master() as db:
        spent=db.get(Record,'model-budget').payload['reserved_cny']
    expected=auth['authorization']['spent_at_start']+receipt['cost_and_reservations_cny']
    if abs(spent-expected)>1e-6:raise ValueError('Master ledger changed; recheck allocations')
    amount=36.84
    if amount+receipt['cost_and_reservations_cny']>50:raise ValueError('Calibration cap exceeded')
    OUT.mkdir()
    from beta.budget import reserve
    rid=reserve({'model':'deepseek-flash-advisor-allocation',
        'cumulative_task_ceiling_cny':auth['authorization']['spent_at_start']+50},amount)
    allocation={'master_reservation_id':rid,'amount_cny':amount,'master_start_cny':spent,
        'authorization':'lifecycle-budget-20261211.json','scope':'Remaining first calibration slice only; no extra authorization',
        'phase_ceilings_cny':{'nodes':14,'lifecycle':28,'retests':36.84}}
    write(OUT/'allocation.json',allocation)
    profiles=read(SOURCE/'profiles.json')
    for p in profiles.values():p['cumulative_task_ceiling_cny']=14
    write(OUT/'profiles.json',profiles)
    sessions=configure();Base.metadata.create_all(factory(URL)[0])
    with sessions() as db:
        put(db,'budget',{'approved':True,'reserved_cny':0,'limit_cny':amount,'authorizations':[allocation]},id='model-budget');db.commit()
    cfg=read(SOURCE/'configuration.json'); graph=read(SOURCE/'catalog.json')
    cases=read(ROOT/'private/lifecycle-20261211/selected-reviewed.json')['cases']
    write(OUT/'catalog.json',graph)
    for arm in 'ABCD':
        target=OUT/arm;target.mkdir()
        config=advisor_methods(cfg) if arm in 'BD' else deepcopy(cfg)
        snap=compile_catalog_release(config,graph,trial=True)
        with sessions() as db:
            r=put(db,'release',snap,owner='advisor-'+arm);db.commit();release_id=r.id
        write(target/'configuration.json',config)
        write(target/'manifest.json',{'release_id':release_id,'digest':snap['digest'],'model_spec':snap['model_spec'],
            'arm':arm,'prepared_context':arm in 'CD','method_candidate':arm in 'BD'})
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/advisor_methods_20261211.py',
        ROOT/'scripts/causal_replay_20261209.py',ROOT/'scripts/replay_integrity.py',OUT/'catalog.json',OUT/'profiles.json',
        *(OUT/a/'configuration.json' for a in 'ABCD')]
    write(OUT/'manifest.json',{'nodes':[{'case':c,'turn':t} for c,t in NODES],
        'lifecycle_cases':[1495,870,1535,1501,1781,1594],
        'held_out_for_this_trial':[1501,1781,1594], 'cases':cases,
        'files':{str(p.relative_to(ROOT)):hash_file(p) for p in files},
        'catalog_sha256':hash_file(OUT/'catalog.json'),
        'scope':'Identical current business catalogue for all four arms; historical replies are communication, not product truth. No legacy price import.'})
    coverage=[]
    for e in graph['entities']:
        if e['kind']!='route':continue
        coverage.append({'id':e['id'],'names':e['names'],'facts':len(e['facts']),
            'materials':len(e.get('material_ids',[])),
            'prices':[p['id'] for p in graph['prices'] if p['product_id']==e['id']],
            'introductions':[p['id'] for p in graph['introductions'] if p['product_id']==e['id']],
            'evidence':e['evidence'], 'status':'current_source_coverage_only_not_acceptance'})
    write(OUT/'coverage.json',coverage)
    print(json.dumps({'frozen_nodes':len(NODES),'arms':4,'allocation_cny':amount,'routes':len(coverage)}))


def verify():
    manifest=read(OUT/'manifest.json')
    for p,h in manifest['files'].items():
        if hash_file(ROOT/p)!=h:raise ValueError('Frozen source changed: '+p)
    return manifest


async def node(args, *, batch_ceiling=None):
    import beta.catalog_runtime as runtime
    from beta.advisor_context import prepare_advisor_context
    manifest=verify();arm_manifest=read(OUT/args.arm/'manifest.json')
    case=next(c for c in manifest['cases'] if c['source_conversation_id']==args.case)
    index=args.turn-1;clock=case['turn_times'][index];customer_text=case['turns'][index]
    target=OUT/args.arm/f'node-{args.case}-{args.turn}-r{args.repeat}.json'
    if target.exists():raise ValueError('Preserve existing attempt')
    runtime.prepare_advisor_context=prepare_advisor_context if args.arm in 'CD' else lambda s,m,c:{k:deepcopy(v) for k,v in c.items() if k!='conversation_focus'}
    limit=14 if args.repeat==1 else 36.84
    sessions=configure(limit if batch_ceiling is None else min(limit,batch_ceiling))
    prior,excluded=historical_prefix(case,clock,customer_text)
    result={'case':args.case,'turn':args.turn,'arm':args.arm,'repeat':args.repeat,'input':customer_text,
        'status':'pending','historical_prefix':prior,'business_time':clock,
        'scope':'Real historical node, not continuous lifecycle; historical claims are not current catalogue facts',
        'release_digest':arm_manifest['digest'],'excluded_source_events':excluded}
    traces=OUT/'requests'/f'{args.arm}-{args.case}-{args.turn}-r{args.repeat}';traces.mkdir(parents=True)
    expected=[]
    def observer(body):
        assert_wire_prefix(body,expected)
        write(traces/f'{len(list(traces.glob("*.json")))+1:03d}.json',{'body':body,
            'integrity':{'source_order_verified':True,'dialogue_roles_verified':True},
            'scope':'Actual request, no headers or credentials or hidden reasoning'})
    with frozen_business_time(clock):
        with sessions() as db:
            customer=put(db,'customer',Customer().model_dump(mode='json'))
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'))
            session=put(db,'session',{'release_id':arm_manifest['release_id'],'trip_id':trip.id,'mode':case['mode'],'evaluation':'advisor-node'},owner='evaluation')
            rows=seed_history(db,session.id,prior)
            message=receive_customer(db,session,customer_text,clock)
            rows.append(message)
            assert_history_order(db,session.id,[r.id for r in rows])
            expected.extend({'role':r.payload['role'],'content':
                ('[event_id='+r.id+'] ' if r.payload['role']=='user' else '')+
                ('[Advisor reply] ' if r.payload.get('actor')=='advisor' else '')+r.payload['content']} for r in rows[-40:])
            job=Job(kind='evaluation_turn',status='running',dedup_key=uid(),owner=session.id,
                payload={'revision':session.revision,'message_id':message.id})
            db.add(job);db.flush();sid,jid=session.id,job.id;db.commit()
        result.update(session_id=sid,job_id=jid,source_order_verified=True);write(target,result)
        try:
            await runtime.reception(sessions,jid,lambda profile:Provider(profile,request_observer=observer))
            with sessions() as db:
                result['response']=collect_turn(db,jid,sid,customer_text)
                result['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
            result['status']='recorded'
        except Exception as exc:
            result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
            with sessions() as db:
                j=db.get(Job,jid);j.status='failed';j.error=result['error'];db.commit()
        write(target,result)
    print(json.dumps({k:result[k] for k in ('case','turn','arm','status')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node']);p.add_argument('--arm',choices=list('ABCD'),default='D')
    p.add_argument('--case',type=int);p.add_argument('--turn',type=int);p.add_argument('--repeat',type=int,default=1)
    args=p.parse_args()
    if args.action=='freeze':freeze()
    else:asyncio.run(node(args))
