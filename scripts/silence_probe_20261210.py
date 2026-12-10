"""One isolated continuation of a completed real tape; not a new lifecycle pass."""
import asyncio
from copy import deepcopy
from datetime import timezone
import hashlib
import json
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.business_trial_20261210 import OUT,replay
from beta.db import Job,Record,put
from beta.catalog_release import compile_catalog_release
from beta.followup_schedule import finish_turn
from beta.followups import prepare_followup
from beta.business_clock import frozen_business_time
from beta.catalog_runtime import reception
from beta.providers import Provider
from beta.evaluation_checkpoint import collect_turn


async def main():
    path=OUT/'silence-probe.json'
    if path.exists():raise ValueError('Probe already started; inspect evidence, never retry automatically')
    sessions=replay.configure()
    tape=replay.read(OUT/'1341-B-1.json');last=tape['dialogue'][-1]
    with sessions() as db:
        session=db.get(Record,tape['session_id']);old=db.get(Record,session.payload['release_id'])
        cfg=deepcopy(old.payload['config']);cfg['policy']['silence_evaluation_enabled']=True
        snapshot=compile_catalog_release(cfg,replay.read(OUT/'candidate/catalog.json'),trial=True)
        release=put(db,'release',snapshot,owner='silence-probe')
        before=deepcopy(session.payload)
        session.payload={**session.payload,'release_id':release.id}
        origin=db.get(Job,last['job_id'])
        with frozen_business_time(last['business_time']):
            finish_turn(db,origin,session,snapshot['config']['policy'],origin.result['message_id'])
        task=db.get(Job,session.payload['followup']['job_id'])
        assert task.payload['scheduling_source']=='silence_policy'
        tid=task.id;due=task.available_at.replace(tzinfo=timezone.utc)
        data={'scope':'Isolated terminal branch of #1341; customer tape unchanged. Policy enabled after the prior paid lifecycle. Not evidence that the whole new lifecycle passed.',
              'session_id':session.id,'before_session':before,'release_id':release.id,'digest':snapshot['digest'],
              'source_result':'1341-B-1.json','job_id':tid,'due_at':due.isoformat(),'status':'prepared',
              'files':{str(p.relative_to(ROOT)):hashlib.sha256(p.read_bytes()).hexdigest() for p in [*sorted((ROOT/'beta').glob('*.py')),Path(__file__)]}}
        task.status='running';db.commit()
    replay.write(path,data)
    traces=OUT/'requests/silence-probe';traces.mkdir(exist_ok=True)
    def observer(body):
        replay.write(traces/f'{len(list(traces.glob("*.json")))+1:03}.json',{'body':body})
    with frozen_business_time(due):
        ready=prepare_followup(sessions,tid)
        if ready:await reception(sessions,tid,lambda profile:Provider(profile,request_observer=observer))
        with sessions() as db:
            data['result']=collect_turn(db,tid,tape['session_id'],None)
            data['spent_and_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
            data['status']='finished'
    replay.write(path,data)
    print(json.dumps({'status':data['result']['job_status'],'action':data['result'].get('terminal_action'),
        'output':data['result']['output'],'batch_cny':data['spent_and_reserved_cny']},ensure_ascii=False))


if __name__=='__main__':asyncio.run(main())
