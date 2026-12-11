"""Source-faithful nodes; historical experiments remain immutable evidence."""
import argparse
import asyncio
from pathlib import Path
import sys
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts import advisor_trial_20261211 as trial
from scripts.replay_integrity import historical_prefix, seed_history, assert_history_order, assert_wire_prefix
from scripts.advisor_conversation_methods_20261211 import conversation_methods
from beta.catalog_release import compile_catalog_release
from beta.db import Record, Job, put, uid
from beta.domain import Customer, TripNeeds
from beta.business_clock import frozen_business_time
from beta.customer_events import receive_customer
from beta.providers import Provider
from beta.evaluation_checkpoint import collect_turn

PARENT=ROOT/'private/advisor-history-20261211'
OUT=PARENT/'ordered-v3'
URL='sqlite:///'+(PARENT/'replays.db').as_posix()


def configure():
    trial.OUT=OUT;trial.URL=URL
    return trial.configure(12)


def freeze():
    if OUT.exists():raise ValueError('Preserve frozen trial')
    trial.OUT=PARENT;trial.URL=URL;sessions=trial.configure(12)
    with sessions() as db:
        b=db.get(Record,'model-budget').payload
        if not b['approved'] or b['limit_cny']!=12:raise ValueError('Expected existing allocation')
    OUT.mkdir()
    graph=trial.read(PARENT/'catalog.json');baseline=trial.read(PARENT/'C/configuration.json')
    trial.write(OUT/'catalog.json',graph);trial.write(OUT/'profiles.json',trial.read(PARENT/'profiles.json'))
    for arm in 'CD':
        (OUT/arm).mkdir();cfg=baseline if arm=='C' else conversation_methods(baseline)
        trial.write(OUT/arm/'configuration.json',cfg)
        snap=compile_catalog_release(cfg,graph,trial=True)
        with sessions() as db:r=put(db,'release',snap,owner='ordered-'+arm);db.commit();rid=r.id
        trial.write(OUT/arm/'manifest.json',{'release_id':rid,'digest':snap['digest'],'model_spec':snap['model_spec']})
    manifest=trial.read(PARENT/'manifest.json')
    files=[*sorted((ROOT/'beta').glob('*.py')),Path(__file__),ROOT/'scripts/replay_integrity.py',
        ROOT/'scripts/advisor_conversation_methods_20261211.py',ROOT/'scripts/advisor_trial_20261211.py',
        OUT/'catalog.json',OUT/'profiles.json',*(OUT/a/'configuration.json' for a in 'CD')]
    manifest.update(files={str(p.relative_to(ROOT)):trial.hash_file(p) for p in files},
        experiment='Original dialogue source order, non-dialogue system events excluded, actual wire prefix checked before reserve/send. C/D differ only by consultation skill. Earlier time-tied/random-ID node comparisons are not valid controlled evidence.')
    trial.write(OUT/'manifest.json',manifest)
    print('Frozen ordered C/D trial; existing allocation only')


async def node(args):
    import beta.catalog_runtime as runtime
    sessions=configure();manifest=trial.verify();arm=trial.read(OUT/args.arm/'manifest.json')
    case=next(c for c in manifest['cases'] if c['source_conversation_id']==args.case)
    clock=case['turn_times'][args.turn-1];text=case['turns'][args.turn-1]
    target=OUT/args.arm/f'node-{args.case}-{args.turn}-r{args.repeat}.json'
    if target.exists():raise ValueError('Preserve previous attempt')
    prior, excluded=historical_prefix(case,clock,text)
    result={'case':args.case,'turn':args.turn,'arm':args.arm,'repeat':args.repeat,'input':text,
        'historical_prefix':prior,'excluded_source_events':excluded,'business_time':clock,
        'status':'pending','scope':'Real node, not a continuous lifecycle or historical-fare validation',
        'release_digest':arm['digest']}
    trace=OUT/'requests'/f'{args.arm}-{args.case}-{args.turn}-r{args.repeat}';trace.mkdir(parents=True)
    expected=[]
    def observe(body):
        assert_wire_prefix(body,expected)
        trial.write(trace/f'{len(list(trace.glob("*.json")))+1:03d}.json',{'body':body,
            'integrity':{'source_order_verified':True,'dialogue_roles_verified':True},
            'scope':'Actual request; no headers, credentials or hidden reasoning'})
    with frozen_business_time(clock):
        with sessions() as db:
            customer=put(db,'customer',Customer().model_dump(mode='json'))
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'))
            session=put(db,'session',{'release_id':arm['release_id'],'trip_id':trip.id,'mode':case['mode'],'evaluation':'ordered-node'},owner='evaluation')
            rows=seed_history(db,session.id,prior)
            current=receive_customer(db,session,text,clock);rows.append(current)
            assert_history_order(db,session.id,[r.id for r in rows])
            expected.extend({'role':r.payload['role'],'content':
                ('[event_id='+r.id+'] ' if r.payload['role']=='user' else '')+
                ('[Advisor reply] ' if r.payload.get('actor')=='advisor' else '')+r.payload['content']} for r in rows[-40:])
            job=Job(kind='evaluation_turn',status='running',dedup_key=uid(),owner=session.id,
                payload={'revision':session.revision,'message_id':current.id})
            db.add(job);db.flush();sid,jid=session.id,job.id;db.commit()
        result.update(session_id=sid,job_id=jid,source_order_verified=True);trial.write(target,result)
        try:
            await runtime.reception(sessions,jid,lambda p:Provider(p,request_observer=observe))
            with sessions() as db:
                result['response']=collect_turn(db,jid,sid,text)
                result['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
            result['status']='recorded'
        except Exception as exc:
            result.update(status='failed',error=type(exc).__name__+': '+str(exc)[:180])
            with sessions() as db:
                j=db.get(Job,jid);j.status='failed';j.error=result['error'];db.commit()
        trial.write(target,result)
    print(trial.json.dumps({k:result[k] for k in ('case','turn','arm','status')},ensure_ascii=False),flush=True)


if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['freeze','node']);p.add_argument('--case',type=int);p.add_argument('--turn',type=int)
    p.add_argument('--arm',choices=['C','D'],default='D');p.add_argument('--repeat',type=int,default=1);args=p.parse_args()
    if args.action=='freeze':freeze()
    else:asyncio.run(node(args))
