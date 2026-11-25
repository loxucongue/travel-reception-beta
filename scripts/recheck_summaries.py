"""Rebuild summaries of two isolated load sessions, preserving failed evidence."""
import json,shlex,time
from pathlib import Path
from test_host import connect

ids=json.loads(Path('private/public-load.json').read_text(encoding='utf8'))['sessions']
source=r'''
import os,sys,json,time
from pathlib import Path
root=Path('/opt/reception-beta');sys.path.insert(0,str((root/'current').resolve()))
for line in (root/'config/runtime.env').read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
from beta.db import factory,Job,Record
from sqlalchemy import select
_,sessions=factory();ids=json.load(sys.stdin);jobs=[]
with sessions() as db:
 for sid in ids:
  s=db.get(Record,sid)
  assert s and s.payload['release_id']=='paid-rehearsal-20261125'
  key='post-release-summary:'+sid+':'+str(s.revision)
  job=db.scalar(select(Job).where(Job.dedup_key==key))
  if not job:
   job=Job(kind='summary',dedup_key=key,owner=sid,payload={'revision':s.revision});db.add(job);db.flush()
  jobs.append(job.id)
 db.commit()
end=time.monotonic()+180
while time.monotonic()<end:
 with sessions() as db:
  result=[{'id':jid,'status':db.get(Job,jid).status,'error':db.get(Job,jid).error,
   'summary':db.get(Record,db.get(Job,jid).owner).payload.get('summary')} for jid in jobs]
 if all(r['status'] not in ('queued','running') for r in result):break
 time.sleep(2)
(root/'evidence/summary-recheck.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
print(json.dumps(result,ensure_ascii=False))
'''
with connect() as c:
    stdin,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=200)
    stdin.write(json.dumps(ids));stdin.channel.shutdown_write()
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:300])
    Path('private/summary-recheck.json').write_text(value,encoding='utf8')
    print(json.dumps([{'status':r['status'],'error':r['error']} for r in json.loads(value)]))
