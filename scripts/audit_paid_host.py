import json,shlex
from pathlib import Path
from test_host import connect
source=r'''
import os,sys,json,subprocess
from pathlib import Path
root=Path('/opt/reception-beta');sys.path.insert(0,str((root/'current').resolve()))
for line in (root/'config/runtime.env').read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
from beta.db import factory,Job,Record
from sqlalchemy import select,func
_,sessions=factory()
with sessions() as db:
 result={'runtime':json.loads((root/'evidence/runtime.json').read_text()),
 'budget':db.get(Record,'model-budget').payload,
 'jobs':[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))],
 'failures':[{'kind':j.kind,'status':j.status,'error':j.error,'created_at':str(j.created_at)} for j in db.scalars(select(Job).where(Job.status.in_(['failed','interrupted'])))],
 'roles':[r.payload['role'] for r in db.scalars(select(Record).where(Record.kind=='user'))],
 'memory':subprocess.check_output(['free','-m'],text=True)}
 (root/'evidence/paid-audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2))
 print(json.dumps(result,ensure_ascii=False))
'''
with connect() as c:
    _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=45)
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:400])
    Path('private/paid-host-audit.json').write_text(value,encoding='utf8')
    data=json.loads(value);print(json.dumps({k:data[k] for k in ('budget','jobs','failures')},ensure_ascii=False))
