"""Historical-node comparison, distinct from continuous Beta lifecycle replay."""
import argparse,asyncio,hashlib,json,sys
from pathlib import Path
from datetime import datetime
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from scripts.lifecycle_calibration_20261211 import BATCH,URL,read,write,replay
from beta.db import Record,Job,put,uid
from beta.domain import Customer,TripNeeds
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.providers import Provider
from beta.evaluation_checkpoint import collect_turn

async def run(args):
    target_dir=BATCH/args.tag if args.tag else BATCH
    manifest=read(target_dir/'manifest.json')
    for p,h in manifest['files'].items():
        if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h:raise ValueError('Frozen file changed')
    case=next(c for c in manifest['cases'] if c['source_conversation_id']==args.case)
    index=args.turn-1;clock=case['turn_times'][index];text=case['turns'][index]
    target=target_dir/f'node-{args.case}-{args.turn}.json'
    if target.exists():raise ValueError('Node already attempted; preserve evidence')
    prior=[]
    for e in case['timeline']:
        if datetime.fromisoformat(e['timestamp'].replace('Z','+00:00'))>=datetime.fromisoformat(clock.replace('Z','+00:00')):break
        if e['private'] or not e['text'].strip():continue
        prior.append({'role':'user' if e['direction']=='incoming' else 'assistant','content':e['text'],
                      'occurred_at':e['timestamp'],**({'actor':'advisor'} if e['attribution'] in ['manual','inferred_human'] else {})})
    # This node set uses single-message customer turns, inspected before running.
    result={'case':args.case,'turn':args.turn,'status':'pending','scope':'Historical public context + one new answer; not an autonomous lifecycle. No historical tool result or product assertion is promoted to current fact.',
            'prior_message_count':len(prior),'input':text,'harness_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
    write(target,result)
    replay.OUT=target_dir;replay.URL=URL;sessions=replay.configure()
    with frozen_business_time(clock):
        with sessions() as db:
            customer=put(db,'customer',Customer().model_dump(mode='json'))
            trip=put(db,'trip',TripNeeds(customer_id=customer.id).model_dump(mode='json'))
            session=put(db,'session',{'release_id':manifest['release_id'],'trip_id':trip.id,'mode':case['mode'],'evaluation':'historical-node'},owner='node')
            for m in prior:put(db,'message',m,owner=session.id)
            m=put(db,'message',{'role':'user','content':text,'occurred_at':clock},owner=session.id)
            job=Job(kind='evaluation_turn',status='running',dedup_key=uid(),owner=session.id,payload={'revision':session.revision,'message_id':m.id})
            db.add(job);db.flush();sid,jid=session.id,job.id;db.commit()
        try:
            await reception(sessions,jid,Provider)
            with sessions() as db:
                result['response']=collect_turn(db,jid,sid,text);result['status']='recorded';result['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
        except Exception as e:result['status']='failed';result['error']=type(e).__name__+': '+str(e)[:150]
    write(target,result);print(json.dumps({'case':args.case,'turn':args.turn,'status':result['status']}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--case',type=int,required=True);p.add_argument('--turn',type=int,required=True);p.add_argument('--tag',default='');asyncio.run(run(p.parse_args()))

