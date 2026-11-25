import json,shlex
from pathlib import Path
from test_host import connect

source=r'''
import json,time,os,sys,subprocess
from pathlib import Path
root=Path('/opt/reception-beta')
sys.path.insert(0,str((root/'current').resolve()))
for line in (root/'config/runtime.env').read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
from beta.db import factory,Job,Record
from sqlalchemy import select,func
_,sessions=factory();samples=[];start=time.monotonic()
while time.monotonic()-start<1800:
 with sessions() as db:
  counts=[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
  budget=db.get(Record,'model-budget').payload
 mem={line.split(':')[0]:line.split(':')[1].strip() for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemAvailable:','SwapFree:'))}
 samples.append({'unix':time.time(),'load':list(os.getloadavg()),'memory':mem,'jobs':counts,'budget_upper_cny':budget['reserved_cny']})
 (root/'evidence/load-resources.json').write_text(json.dumps({'elapsed':time.monotonic()-start,'samples':samples,'complete':False}))
 time.sleep(30)
result={'elapsed':time.monotonic()-start,'samples':samples,'complete':True}
(root/'evidence/load-resources.json').write_text(json.dumps(result))
print(json.dumps(result))
'''
with connect() as c:
    _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=1900)
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:300])
    Path('private/load-resources.json').write_text(value,encoding='utf8')
    print('Resource observation saved',len(json.loads(value)['samples']),'samples')
