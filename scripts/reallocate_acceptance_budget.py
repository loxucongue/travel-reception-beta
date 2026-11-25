"""Move existing authorized funds; lower local cap before raising server cap."""
import argparse,json,sqlite3,shlex
from pathlib import Path
from test_host import connect

parser=argparse.ArgumentParser();parser.add_argument('--local-cap',type=float,default=40);args=parser.parse_args()
local_cap=args.local_cap;server_cap=50-local_cap;assert 0<local_cap<50
allocation=json.loads(Path('private/budget-allocation.json').read_text(encoding='utf8'))
assert allocation['approved_total_cny']==50
def set_local():
 d=sqlite3.connect('private/real-acceptance.db',timeout=30);d.execute('BEGIN IMMEDIATE')
 p=json.loads(d.execute("select payload from records where id='model-budget'").fetchone()[0]);assert p['reserved_cny']<=local_cap
 p.update(limit_cny=local_cap,authorization=f'Original30 + additional20 approved; local{local_cap}/server{server_cap}; total50 unchanged')
 d.execute("update records set payload=?,revision=revision+1 where id='model-budget'",(json.dumps(p),));d.commit();d.close()
if local_cap<=allocation['local_cap_cny']:set_local()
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
 b=db.scalar(select(Record).where(Record.id=='model-budget').with_for_update());assert b.payload['reserved_cny']<=SERVER_CAP
 before=dict(b.payload);b.payload={**before,'limit_cny':SERVER_CAP,'authorization':'Original30 + additional20 approved; total50 unchanged'};b.revision+=1
 put(db,'budget_allocation',{'before':before,'after':b.payload,'local_cap':LOCAL_CAP,'total_authorized':50});db.commit()
 print(json.dumps({'server_limit_cny':SERVER_CAP,'reserved_cny':b.payload['reserved_cny']}))
'''
source=source.replace('SERVER_CAP',str(server_cap)).replace('LOCAL_CAP',str(local_cap))
with connect() as c:
 _,out,err=c.exec_command('/opt/reception-beta/venv/bin/python -c '+shlex.quote(source),timeout=60)
 value,error=out.read().decode(),err.read().decode()
 if out.channel.recv_exit_status():raise RuntimeError(error[:300])
 print(value)
if local_cap>allocation['local_cap_cny']:set_local()
Path('private/budget-allocation.json').write_text(json.dumps({'approved_total_cny':50,'additional_cny':20,'local_cap_cny':local_cap,'server_cap_cny':server_cap,'local_ledger':'real-acceptance.db','server_ledger':'PostgreSQL model-budget'}),encoding='utf8')
