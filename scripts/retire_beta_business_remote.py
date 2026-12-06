"""Pinned maintenance only. Does not switch or restart application services."""
import argparse
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
from urllib.request import urlopen

def main():
    p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');p.add_argument('--expected-digest');a=p.parse_args()
    assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
    root=Path('/opt/reception-beta');checkout=Path(__file__).resolve().parents[1]
    lock=open('/run/lock/reception-beta-deploy.lock','w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    state=json.loads((root/'evidence/runtime.json').read_text())
    current=(root/'current').resolve()
    assert current.name==state['sha']=='e85ab19c2e4ea1d7936435275079f3ea86534799'
    units={name:subprocess.check_output(['systemctl','show',name,'-p','MainPID,ExecMainStartTimestamp,EnvironmentFiles'],text=True) for name in (state['api'],state['worker'])}
    envpath=root/'config'/('release-'+state['sha'][:8]+'.env')
    assert all(str(envpath) in value for value in units.values())
    assert json.load(urlopen(f"http://127.0.0.1:{state['port']}/api/health",timeout=10))['version']==state['sha']
    for line in envpath.read_text().splitlines():
        if '=' in line:
            key,value=line.split('=',1);os.environ[key]=value
    sys.path.insert(0,str(checkout))
    from beta.db import factory
    from retire_legacy_route_data import retire
    engine,sessions=factory()
    assert engine.url.drivername=='postgresql+psycopg' and engine.url.host=='127.0.0.1' and engine.url.database=='beta'
    backup=root/'backups/business-reset-20261206';backup.mkdir(mode=0o700,parents=True,exist_ok=True)
    result=retire(engine,sessions,backup,a.expected_digest,a.apply)
    result.update(runtime_sha=state['sha'],maintenance_sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=checkout,text=True).strip(),database={'host':engine.url.host,'port':engine.url.port,'database':engine.url.database})
    after={name:subprocess.check_output(['systemctl','show',name,'-p','MainPID,ExecMainStartTimestamp,EnvironmentFiles'],text=True) for name in units}
    assert units==after and (root/'current').resolve()==current
    result['services_unchanged']=True
    evidence=root/'evidence'/('business-reset-20261206'+('-applied' if a.apply else '-preflight')+'.json')
    evidence.write_text(json.dumps(result,ensure_ascii=False,indent=2));evidence.chmod(0o600)
    print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':main()
