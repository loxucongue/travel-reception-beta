"""Read-only final evidence, limited to Beta records and preserved service fingerprints."""
import json,shlex
from pathlib import Path
from test_host import connect
source=r'''
import os,json,sys,subprocess,hashlib
from datetime import datetime
from pathlib import Path
root=Path('/opt/reception-beta');state=json.loads((root/'evidence/runtime.json').read_text());checkout=(root/'current').resolve()
assert checkout.name==state['sha'];assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
for line in (root/'config'/('release-'+state['sha'][:8]+'.env')).read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
sys.path.insert(0,str(checkout))
from beta.db import factory,Record,Job
from sqlalchemy import select,func
_,sessions=factory()
with sessions() as db:
 cutoff=state.get('verified_at','2026-11-25T17:11:17+00:00')
 jobs=[{'kind':j.kind,'status':j.status,'error':j.error,'created_at':j.created_at.isoformat(),'result':j.result} for j in db.scalars(select(Job).where(Job.created_at>=datetime.fromisoformat(cutoff)))]
 rows=[list(r) for r in db.execute(select(Record.kind,func.count()).where(Record.kind.in_(['route','material','offer','scenario','customer','trip'])).group_by(Record.kind))]
 budget=db.get(Record,'model-budget').payload
 queue=[list(r) for r in db.execute(select(Job.kind,Job.status,func.count()).group_by(Job.kind,Job.status))]
manifest=json.loads((checkout/'web/manifest.json').read_text())
assert all(hashlib.sha256((checkout/'web'/p).read_bytes()).hexdigest()==h for p,h in manifest.items())
oom=subprocess.run(['journalctl','-k','--since',cutoff,'--grep','Out of memory|Killed process|oom-kill','--no-pager'],text=True,capture_output=True)
if oom.returncode not in (0,1) or oom.stderr.strip():raise RuntimeError('Could not inspect kernel OOM records: '+oom.stderr[:300])
data={'runtime':state,'records':rows,'jobs_since_cutover':jobs,'queue':queue,'server_budget':budget,'web_manifest_verified':True,
 'backup':json.loads((root/'backups'/('release-'+state['sha'][:8])/'manifest.json').read_text()),
 'memory':subprocess.check_output(['free','-m'],text=True),'disk':subprocess.check_output(['df','-h',str(root)],text=True),
 'active_units':subprocess.check_output(['systemctl','is-active',state['api'],state['worker']],text=True),
 'unit_resources':subprocess.check_output(['systemctl','show',state['api'],state['worker'],'-p','Id,MainPID,NRestarts,MemoryCurrent,MemoryPeak,Result'],text=True),
 'kernel_oom_since_cutover':{'exit_code':oom.returncode,'output':oom.stdout},
 'recent_service_log':subprocess.check_output(['journalctl','-u',state['api'],'-u',state['worker'],'--since',cutoff,'-n','30','--no-pager'],text=True)}
(root/'evidence/all-route-final.json').write_text(json.dumps(data,ensure_ascii=False,indent=2))
print(json.dumps(data,ensure_ascii=False))
'''
with connect() as c:
 _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=60)
 value,error=out.read().decode(),err.read().decode()
 if out.channel.recv_exit_status():raise RuntimeError(error[:600])
 Path('private/all-route-host-evidence.json').write_text(value,encoding='utf8')
 data=json.loads(value);print(json.dumps({k:data[k] for k in ('runtime','records','server_budget','web_manifest_verified','memory','active_units')}))
