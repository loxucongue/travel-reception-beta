"""Retire only the authorized test stack after independent Beta acceptance."""
import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import time
import urllib.request


def run(args, **kwargs):
    return subprocess.run(args,check=True,timeout=150,**kwargs)


assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
lock=open('/run/lock/reception-beta-deploy.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
root=Path('/opt/reception-beta')
assert json.load(urllib.request.urlopen('http://127.0.0.1:18019/api/health',timeout=5))['ready']
accept=json.loads((root/'evidence/public-acceptance.json').read_text())
assert len(accept['checks'])>=7 and accept['paid_requests']==0
backup=Path('/opt/reception-beta/backups/20261125T120323Z')
manifest=json.loads((backup/'manifest.json').read_text());assert manifest['database_restore_verified']
original=json.loads((backup/'containers.json').read_text())
names=['chatwoot-test-sidekiq-1','chatwoot-test-rails-1','chatwoot-test-redis-1','chatwoot-test-postgres-1']
current=json.loads(subprocess.check_output(['docker','inspect',*names],text=True))
expected={c['Name']:c['Id'] for c in original}
for c in current:
    assert c['Config']['Labels']['com.docker.compose.project']=='chatwoot-test'
    assert expected[c['Name']]==c['Id'], 'Test container changed; stop retirement'
all_before=json.loads(subprocess.check_output(['docker','inspect',*subprocess.check_output(['docker','ps','-q'],text=True).split()],text=True))
protected={c['Name']:c['Id'] for c in all_before if c['Name'].lstrip('/') not in names}
cfg={}
for line in Path('/opt/chatwoot-test/.env').read_text().splitlines():
    if '=' in line and not line.startswith('#'):
        k,v=line.split('=',1);cfg[k]=v.strip().strip('"').strip("'")
env={**os.environ,'REDISCLI_AUTH':cfg.get('REDIS_PASSWORD','')}
def redis(*args):
    output=subprocess.check_output(['docker','exec','-e','REDISCLI_AUTH','chatwoot-test-redis-1','redis-cli','--raw',*args],env=env,text=True).strip()
    if 'NOAUTH' in output or 'WRONGPASS' in output:raise RuntimeError('Cannot verify old queue drain')
    return output
run(['docker','kill','--signal=TSTP','chatwoot-test-sidekiq-1'],capture_output=True)
for _ in range(12):
    processes=redis('SMEMBERS','processes').splitlines()
    busy=sum(int(redis('HGET',p,'busy') or 0) for p in processes)
    if not busy:break
    time.sleep(5)
else:raise RuntimeError('Old Sidekiq still has in-flight work; no removal')
site=Path('/etc/nginx/sites-available/travelgu-guilin.conf')
before=site.read_text()
pattern=r'    location = /__chatwoot_test/[^\n]+ \{.*?\n    \}'
after,count=re.subn(pattern,'    location ^~ /__chatwoot_test/ { return 410; }',before,flags=re.S)
assert count==1,'Dedicated test route not uniquely identified'
(root/'evidence/nginx-before-retirement.conf').write_text(before)
site.write_text(after)
try:
    run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx'])
except Exception:
    site.write_text(before);run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx']);raise
run(['systemctl','stop','chatwoot-test-integration.service'])
run(['systemctl','disable','chatwoot-test-integration.service'],capture_output=True)
for name in names:
    run(['docker','stop','--time','90',name],capture_output=True)
    run(['docker','rm',name],capture_output=True)
# Keep volumes and the original directory for rollback; no prune, volume rm or recursive delete.
all_after=json.loads(subprocess.check_output(['docker','inspect',*subprocess.check_output(['docker','ps','-q'],text=True).split()],text=True))
actual={c['Name']:c['Id'] for c in all_after}
assert all(actual.get(name)==id for name,id in protected.items()),'Protected container changed'
report={'removed_containers':names,'disabled_service':'chatwoot-test-integration.service','busy_jobs_at_stop':busy,
    'preserved_volumes':['chatwoot-test_storage','chatwoot-test_postgres','chatwoot-test_redis'],
    'rollback_project':'/opt/chatwoot-test','backup':str(backup),'protected_container_ids_unchanged':True,
    'beta_business_effect':'not yet accepted; paid models remain disabled'}
(root/'evidence/retirement.json').write_text(json.dumps(report,indent=2))
print(json.dumps(report))
