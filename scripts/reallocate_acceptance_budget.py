"""Move existing authorized funds; lower local cap before raising server cap."""
import json,sqlite3,shlex
from pathlib import Path
from test_host import connect

d=sqlite3.connect('private/real-acceptance.db',timeout=30)
d.execute('BEGIN IMMEDIATE')
p=json.loads(d.execute("select payload from records where id='model-budget'").fetchone()[0])
assert p['limit_cny'] in (40,45) and p['reserved_cny']<=40
p.update(limit_cny=40,authorization='Original30 + additional20 approved; local40/server10; total50 unchanged')
d.execute("update records set payload=?,revision=revision+1 where id='model-budget'",(json.dumps(p),));d.commit();d.close()
source=r'''
import os,json,sys
from pathlib import Path
root=Path('/opt/reception-beta');state=json.loads((root/'evidence/runtime.json').read_text())
for line in (root/'config'/('release-'+state['sha'][:8]+'.env')).read_text().splitlines():
 if '=' in line:
  k,v=line.split('=',1);os.environ[k]=v
sys.path.insert(0,str((root/'current').resolve()))
from beta.db import factory,Record,put
from sqlalchemy import select
_,sessions=factory()
with sessions() as db:
 b=db.scalar(select(Record).where(Record.id=='model-budget').with_for_update());assert b.payload['limit_cny'] in (5,10)
 before=dict(b.payload);b.payload={**before,'limit_cny':10,'authorization':'Original30 + additional20 approved; local40/server10; total50 unchanged'};b.revision+=1
 put(db,'budget_allocation',{'before':before,'after':b.payload,'local_cap':40,'total_authorized':50});db.commit()
 print(json.dumps({'server_limit_cny':10,'reserved_cny':b.payload['reserved_cny']}))
'''
with connect() as c:
 _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=60)
 value,error=out.read().decode(),err.read().decode()
 if out.channel.recv_exit_status():raise RuntimeError(error[:300])
 print(value)
Path('private/budget-allocation.json').write_text(json.dumps({'approved_total_cny':50,'additional_cny':20,'local_cap_cny':40,'server_cap_cny':10,'local_ledger':'real-acceptance.db','server_ledger':'PostgreSQL model-budget'}),encoding='utf8')
