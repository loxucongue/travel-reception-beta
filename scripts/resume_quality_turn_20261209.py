"""Explicit recovery of one reviewed, pre-tool connection failure in rehearsal.

Preserves the failed job, its reservation and original evidence file. No customer
message is appended again. This is not an automatic runtime retry policy.
"""
import asyncio
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.rehearsal_environment import environment
from beta.db import Record,Job,uid
from beta.catalog_runtime import reception
from beta.evaluation_checkpoint import collect_turn
from beta.business_clock import frozen_business_time
from beta.providers import Provider
from sqlalchemy import select


async def main():
    source=ROOT/'private/quality-evidence-20261209/candidate-l/natural-lifecycles.json'
    out=source.with_name('natural-recovery.json')
    if out.exists():raise ValueError('Keep old evidence; do not rerun the recovery')
    old=json.loads(source.read_text('utf8'))
    assert old['incomplete']['error'].startswith('ConnectError:') and not old.get('completed')
    for name,digest in old['runtime_fingerprint']['files'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest, f'Runtime changed: {name}'
    sessions=environment()
    with sessions() as db:
        failed=db.get(Job,old['incomplete']['job_id'])
        assert failed.status=='failed' and not failed.result
        assert not list(db.scalars(select(Record).where(Record.kind=='tool',Record.id.startswith(failed.id+':',autoescape=True))))
        session=db.get(Record,failed.owner)
        assert session.revision==failed.payload['revision'] and not session.payload.get('handoff')
        msg=db.get(Record,failed.payload['message_id'])
        assert msg.owner==session.id and msg.payload['role']=='user'
        before=db.get(Record,'model-budget').payload['reserved_cny']
        job=Job(kind='evaluation_turn',owner=session.id,status='running',dedup_key=uid(),
                payload={**failed.payload,'recovery_of':failed.id})
        db.add(job);db.flush();jid=job.id;sid=session.id;input_text=msg.payload['content'];db.commit()
    auth=json.loads((ROOT/'private/quality-budget-20261208.json').read_text('utf8'))
    ceiling=min(auth['task_stop_at_reserved_cny'],before+2)
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    for p in profiles.values():p['cumulative_task_ceiling_cny']=ceiling
    profiles['flash_quality']={**profiles['flash'],'thinking':'enabled','reasoning_effort':'low'}
    os.environ['MODEL_PROFILES']=json.dumps(profiles)
    d=deepcopy(old['dialogues'][-1])
    result={k:deepcopy(old[k]) for k in ('release_id','digest','model_spec','runtime_fingerprint')}
    result.update({'dialogues':[d],'cases':[c for c in old['cases'] if c['id']==d['case_id']],
        'inherited_job_ids':[t['job_id'] for t in d['turns']],
        'resumed_from':{'path':str(source.relative_to(ROOT)),'sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'failed_job_id':old['incomplete']['job_id'],'basis':'ConnectError, zero committed tools, no output and unchanged session revision; original reservation retained'},
        'before_reserved_cny':before,'ceiling_cny':ceiling,'pending':{'job_id':jid},
        'assessment':'Execution recovery only; separate source and dialogue review required'})
    def save():out.write_text(json.dumps(result,ensure_ascii=False,indent=2),'utf8')
    class EvidenceProvider(Provider):
        async def stream(self,system,messages,tools,*a,**kw):
            with out.with_suffix('.inputs.jsonl').open('a',encoding='utf8') as f:
                f.write(json.dumps({'system':system,'messages':[{k:v for k,v in m.items() if k!='reasoning_content'} for m in messages],
                    'tool_names':[t['function']['name'] for t in tools]},ensure_ascii=False)+'\n')
            async for event in super().stream(system,messages,tools,*a,**kw):yield event
    save()
    try:
        with frozen_business_time('2026-12-08T15:00:00+08:00'):
            await reception(sessions,jid,provider_factory=EvidenceProvider)
    except Exception as exc:
        with sessions() as db:
            j=db.get(Job,jid);j.status='failed';j.error=type(exc).__name__+': '+str(exc)[:200];db.commit()
        result['incomplete']={'job_id':jid,'error':type(exc).__name__+': '+str(exc)[:200]};save();raise
    with sessions() as db:
        turn=collect_turn(db,jid,sid,input_text)
        result['after_reserved_cny']=db.get(Record,'model-budget').payload['reserved_cny']
    d['turns'].append(turn);result.pop('pending');result['completed']=turn['job_status']=='completed';save()
    print(json.dumps({'job_status':turn['job_status'],'file':str(out)}))


if __name__=='__main__':asyncio.run(main())
