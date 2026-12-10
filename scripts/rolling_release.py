"""Blue/green API and drained worker release for this independent Beta only."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import time
import urllib.request
import shutil
from datetime import datetime,timezone


def run(args,**kwargs):
    kwargs.setdefault('timeout',240)
    return subprocess.run(args,check=True,**kwargs)


assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
root=Path('/opt/reception-beta');checkout=Path(__file__).resolve().parents[1]
sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=checkout,text=True).strip()
lock=open('/run/lock/reception-beta-deploy.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
old=(root/'current').resolve()
state_path=root/'evidence/runtime.json'
state=json.loads(state_path.read_text()) if state_path.exists() else {'port':18019,'api':'reception-beta-api','worker':'reception-beta-worker','sha':old.name}
assert old.name==state['sha']
before_units={name:subprocess.check_output(['systemctl','show',name,'-p','MainPID,ExecMainStartTimestamp'],text=True) for name in (state['api'],state['worker'])}
assert json.load(urllib.request.urlopen(f"http://127.0.0.1:{state['port']}/api/health",timeout=5))['version']==state['sha']
old_manifest=json.loads((old/'web/manifest.json').read_text())
new_manifest=json.loads((checkout/'web/manifest.json').read_text())
for rel,expected in old_manifest.items():
    if rel.startswith('assets/'):
        assert new_manifest.get(rel)==expected,'Old client asset missing from new release'
for rel,expected in new_manifest.items():
    assert hashlib.sha256((checkout/'web'/rel).read_bytes()).hexdigest()==expected
env={}
for line in (root/'config/runtime.env').read_text().splitlines():
    if '=' in line:
        k,v=line.split('=',1);env[k]=v
# Refuse a live migration with in-flight jobs; the old system continues normally.
check="from beta.db import factory,Job;from sqlalchemy import select,func;_,s=factory();d=s();assert d.scalar(select(func.count()).select_from(Job).where(Job.status=='running'))==0"
run([str(root/'venv/bin/python'),'-c',check],cwd=old,env={**os.environ,**env},capture_output=True)
run([str(root/'venv/bin/python'),'-m','pytest','-q','-p','no:cacheprovider'],cwd=checkout,capture_output=True,timeout=600)
run(['chmod','-R','a+rX',str(checkout)])
run(['runuser','-u','reception-beta','--',str(root/'venv/bin/python'),'-c','import beta.api,beta.worker'],cwd=checkout,capture_output=True)
port=18020 if state['port']==18019 else 18019
env['RELEASE_SHA']=sha
# Add comparison profiles without changing the settings pinned by old sessions.
profiles=json.loads(env.get('MODEL_PROFILES','{}'))
for name in ('flash',):
    if name in profiles:
        profiles[name+'_low']={**profiles[name],'thinking':'enabled','reasoning_effort':'low'}
env['MODEL_PROFILES']=json.dumps(profiles,separators=(',',':'))
env.setdefault('BETA_BLOB_ROOT',str(root/'data/blobs'))
blobroot=Path(env['BETA_BLOB_ROOT']).resolve()
assert blobroot.is_relative_to(root/'data'),'Unexpected Beta blob root'
manifest_path=checkout/'seed/materials.json'
if manifest_path.exists():
    for item in json.loads(manifest_path.read_text()):
        assert item['available'],'Catalogue advertises an unavailable material'
        blob=blobroot/item['sha256']
        assert blob.is_file() and blob.stat().st_size==item['bytes'],'Material not staged'
        assert hashlib.sha256(blob.read_bytes()).hexdigest()==item['sha256'],'Material hash mismatch'
envpath=root/'config'/('release-'+sha[:8]+'.env')
envpath.write_text(''.join(k+'='+v+'\n' for k,v in env.items()));envpath.chmod(0o640)
run(['chown','root:reception-beta',str(envpath)])
# A restricted, traceable DB/config snapshot precedes any traffic changes.
backup=root/'backups'/('release-'+sha[:8]);backup.mkdir(mode=0o700,exist_ok=True)
with (backup/'beta.dump').open('wb') as stream:
    run(['docker','exec','reception-beta-postgres','pg_dump','-U','beta','-d','beta','-Fc'],stdout=stream)
(backup/'beta.dump').chmod(0o600)
with (backup/'beta.dump').open('rb') as stream:
    run(['docker','exec','-i','reception-beta-postgres','pg_restore','--list'],stdin=stream,capture_output=True)
shutil.copy2(root/'config/runtime.env',backup/'runtime.env');(backup/'runtime.env').chmod(0o600)
(backup/'runtime.json').write_text(json.dumps(state,indent=2))
(backup/'manifest.json').write_text(json.dumps({'previous':state,'target':sha,'database_sha256':hashlib.sha256((backup/'beta.dump').read_bytes()).hexdigest(),'units':before_units},indent=2))
units={}
for component in ('api','worker'):
    name='reception-beta-'+component+'-'+sha[:8]
    content=(checkout/f'deploy/reception-beta-{component}.service').read_text().replace('WorkingDirectory=/opt/reception-beta/current','WorkingDirectory='+str(checkout)).replace('EnvironmentFile=/opt/reception-beta/config/runtime.env','EnvironmentFile='+str(envpath)).replace('--port 18019','--port '+str(port))
    # Python starts from the pinned checkout; shared dependencies do not change.
    if component=='api':content=content.replace('uvicorn beta.api:create_app','uvicorn --app-dir '+str(checkout)+' beta.api:create_app')
    Path('/etc/systemd/system',name+'.service').write_text(content)
    units[component]=name
run(['systemctl','daemon-reload']);run(['systemctl','start',units['api']])
for _ in range(30):
    try:
        if json.load(urllib.request.urlopen(f'http://127.0.0.1:{port}/api/health',timeout=3))['version']==sha:break
    except Exception:pass
    time.sleep(1)
else:raise RuntimeError('New API not ready; old route preserved')
site=Path('/etc/nginx/sites-available/travelgu-guilin.conf');before=site.read_text()
needle=f"proxy_pass http://127.0.0.1:{state['port']}/api/;"
assert before.count(needle)==1
assert (root/'current').resolve()==old
for name,fingerprint in before_units.items():
    assert subprocess.check_output(['systemctl','show',name,'-p','MainPID,ExecMainStartTimestamp'],text=True)==fingerprint,'Runtime changed during preflight'
evidence=root/'evidence'/sha[:8];evidence.mkdir(mode=0o700,exist_ok=True)
(evidence/'nginx-before.conf').write_text(before)
candidate=root/'current-next';candidate.symlink_to(checkout)
os.replace(candidate,root/'current')
site.write_text(before.replace(needle,f'proxy_pass http://127.0.0.1:{port}/api/;'))
try:
    run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx'])
    observed=[]
    for _ in range(20):
        request=urllib.request.Request('https://www.travlegu.com/__reception_beta/api/health?release='+sha,headers={'Cache-Control':'no-cache','Connection':'close'})
        value=json.load(urllib.request.urlopen(request,timeout=15))['version']
        observed.append(value)
        if value==sha:break
        time.sleep(0.5)
    else:raise RuntimeError('Public route did not converge to ready version: '+str(set(observed)))
    for rel,expected in new_manifest.items():
        with urllib.request.urlopen('https://www.travlegu.com/__reception_beta/'+rel,timeout=15) as r:
            assert hashlib.sha256(r.read()).hexdigest()==expected
    run(['systemctl','start',units['worker']])
    run(['systemctl','is-active','--quiet',units['worker']])
except Exception:
    rollback=root/'current-rollback';rollback.symlink_to(old);os.replace(rollback,root/'current')
    site.write_text(before);run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx'])
    run(['systemctl','stop',units['api']])
    raise
# New API and worker are up before old processes stop receiving work.
run(['systemctl','stop',state['worker']]);run(['systemctl','stop',state['api']])
run(['systemctl','disable',state['worker'],state['api']],capture_output=True)
run(['systemctl','enable',units['worker'],units['api']],capture_output=True)
newstate={'sha':sha,'port':port,**units,'previous':state,'status':'cutover_verified','verified_at':datetime.now(timezone.utc).isoformat()}
state_path.write_text(json.dumps(newstate,indent=2));(evidence/'release.json').write_text(json.dumps(newstate,indent=2))
print(json.dumps(newstate))
