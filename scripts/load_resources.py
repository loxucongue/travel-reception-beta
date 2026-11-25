import argparse,json,shlex
from pathlib import Path
from test_host import connect

source=r'''
import json,time,os,sys,subprocess
from pathlib import Path
root=Path('/opt/reception-beta')
sys.path.insert(0,str((root/'current').resolve()))
state=json.loads((root/'evidence/runtime.json').read_text())
for line in (root/'config'/('release-'+state['sha'][:8]+'.env')).read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
from beta.db import factory,Job,Record
from sqlalchemy import select,func
_,sessions=factory();samples=[];start=time.monotonic();previous=None
while time.monotonic()-start<1800:
 with sessions() as db:
  counts=[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
  budget=db.get(Record,'model-budget').payload
 mem={line.split(':')[0]:line.split(':')[1].strip() for line in Path('/proc/meminfo').read_text().splitlines() if line.startswith(('MemAvailable:','SwapFree:'))}
 ticks=list(map(int,Path('/proc/stat').read_text().splitlines()[0].split()[1:9]))
 cpu=None
 if previous:
  delta=[a-b for a,b in zip(ticks,previous)];total=sum(delta)
  cpu={'busy_percent':100*(total-delta[3]-delta[4])/max(total,1),'iowait_percent':100*delta[4]/max(total,1)}
 previous=ticks
 samples.append({'unix':time.time(),'load':list(os.getloadavg()),'cpu':cpu,'memory':mem,'jobs':counts,'budget_upper_cny':budget['reserved_cny']})
 (root/'evidence/load-resources.json').write_text(json.dumps({'elapsed':time.monotonic()-start,'samples':samples,'complete':False}))
 time.sleep(30)
result={'elapsed':time.monotonic()-start,'samples':samples,'complete':True}
(root/'evidence/load-resources.json').write_text(json.dumps(result))
'''
parser=argparse.ArgumentParser();parser.add_argument('--start',action='store_true');args=parser.parse_args()
with connect() as c:
    command=('systemd-run --unit=reception-beta-resource-observer --collect --property=RuntimeMaxSec=1900 /opt/reception-beta/venv/bin/python -c '+shlex.quote(source)) if args.start else 'cat /opt/reception-beta/evidence/load-resources.json'
    _,out,err=c.exec_command(command,timeout=30)
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:300])
    if args.start:print('Managed 30-minute resource observation started')
    else:
        Path('private/load-resources.json').write_text(value,encoding='utf8')
        print('Resource observation saved',len(json.loads(value)['samples']),'samples; complete:',json.loads(value)['complete'])
