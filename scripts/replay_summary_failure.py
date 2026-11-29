"""Copy only the identified synthetic Beta load failure for a local summary replay."""
import asyncio,json,sys,shlex
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.test_host import connect
from scripts.rehearsal_environment import environment
from beta.db import Record,Job,put,uid
from beta.memory import summarize

source=r'''
import os,sys,json
from datetime import datetime
from pathlib import Path
root=Path('/opt/reception-beta');state=json.loads((root/'evidence/runtime.json').read_text());sys.path.insert(0,str((root/'current').resolve()))
for line in (root/'config'/('release-'+state['sha'][:8]+'.env')).read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
from beta.db import factory,Record,Job
from sqlalchemy import select
_,sessions=factory()
with sessions() as db:
 job=db.scalar(select(Job).where(Job.kind=='summary',Job.status=='failed',Job.created_at>=datetime.fromisoformat('2026-11-25T17:11:17+00:00')).order_by(Job.created_at))
 assert job
 session=db.get(Record,job.owner);assert session.payload['release_id']=='28b7d59130994ad19eb974f56619c7db'
 messages=[r.payload for r in db.scalars(select(Record).where(Record.kind=='message',Record.owner==session.id,Record.created_at<=job.created_at).order_by(Record.created_at,Record.id))]
 print(json.dumps({'failure':job.error,'messages':messages,'source_job':job.id}))
'''
async def main():
    with connect() as c:
        _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=45)
        value,error=out.read().decode(),err.read().decode()
        if out.channel.recv_exit_status():raise RuntimeError(error[:400])
    data=json.loads(value);Path('private/summary-load-failure.json').write_text(value,encoding='utf8')
    sessions=environment()
    from beta.config import seed_config,compile_release
    cfg=seed_config();cfg['provider']='flash'
    import os
    profiles=json.loads(os.environ['MODEL_PROFILES']);profiles['flash'].update(thinking='enabled',reasoning_effort='low');os.environ['MODEL_PROFILES']=json.dumps(profiles)
    results=[]
    for repeat in range(3):
        with sessions() as db:
            release=put(db,'release',compile_release(cfg,[]));s=put(db,'session',{'release_id':release.id,'mode':'zh_sales','synthetic_summary_replay':True})
            for payload in data['messages']:put(db,'message',payload,owner=s.id)
            job=Job(kind='summary',dedup_key=uid(),status='running',owner=s.id,payload={'revision':s.revision});db.add(job);db.commit();jid=job.id;sid=s.id
        try:
            await summarize(sessions,jid)
            with sessions() as db:results.append({'repeat':repeat,'status':db.get(Job,jid).status,'summary':db.get(Record,sid).payload.get('summary'),'task':db.get(Job,jid).result})
        except Exception as exc:results.append({'repeat':repeat,'failure':type(exc).__name__+': '+str(exc)[:200]})
        Path('private/summary-fixed-replay.json').write_text(json.dumps({'source':data['source_job'],'old_error':data['failure'],'results':results},ensure_ascii=False,indent=2),encoding='utf8')
        print(repeat,results[-1].get('status',results[-1].get('failure')),flush=True)
if __name__=='__main__':asyncio.run(main())
