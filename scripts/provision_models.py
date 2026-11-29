"""Fetch committed code through Git before invoking remote model configuration."""
import json,os,subprocess,shlex
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.rehearsal_environment import environment
from scripts.test_host import connect
from beta.db import Record

s=environment()
with s() as db:
    b=db.get(Record,'model-budget');assert b.payload['reserved_cny']<25
    b.payload={**b.payload,'limit_cny':25,'allocation':'30 CNY total = local25 + server5'};db.commit()
Path('private/budget-allocation.json').write_text(json.dumps({'approved_total_cny':30,'local_cap_cny':25,'server_cap_cny':5,'local_ledger':'real-acceptance.db','server_ledger':'PostgreSQL model-budget'},indent=2))
sha=subprocess.check_output(['git','rev-parse','HEAD'],text=True).strip()
# Reuse the pinned checkout already fetched by deploy; this script never uploads source.
with connect() as c:
    command='/opt/reception-beta/venv/bin/python /opt/reception-beta/releases/'+sha+'/scripts/enable_rehearsal_models.py'
    stdin,out,err=c.exec_command(command,timeout=60)
    stdin.write(json.dumps({'key':os.environ['BETA_TEST_MODEL_KEY'],'profiles':json.loads(os.environ['MODEL_PROFILES'])}))
    stdin.channel.shutdown_write()
    result,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:500])
    print(result)
