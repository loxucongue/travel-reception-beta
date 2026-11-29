"""First-install only. Run from a pinned Git checkout on the verified test host.

Does not stop/remove Chatwoot or touch existing website roots.
"""
import fcntl
import json
import os
from pathlib import Path
import secrets
import shutil
import subprocess
import time
import urllib.request


def run(args, **kwargs):
    return subprocess.run(args, check=True, timeout=180, **kwargs)


def main():
    assert subprocess.check_output(['hostname'],text=True).strip() == 'iZt4n5duosw1toc8qionxnZ'
    checkout = Path(__file__).resolve().parents[1]
    sha = subprocess.check_output(['git','rev-parse','HEAD'],cwd=checkout,text=True).strip()
    assert len(sha) == 40 and (checkout/'web/index.html').is_file()
    assert not subprocess.check_output(['git','status','--porcelain'],cwd=checkout,text=True).strip()
    lock = open('/run/lock/reception-beta-deploy.lock','w')
    fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    root = Path('/opt/reception-beta')
    assert not (root/'current').exists(), 'Existing Beta requires a rolling release, not bootstrap'
    if shutil.disk_usage(root).free < 3*1024**3:
        raise RuntimeError('Insufficient disk headroom')
    before = subprocess.check_output(['docker','ps','--format','{{.ID}} {{.Names}}'],text=True)
    os.umask(0o077)
    for name in ('config','data','evidence'):
        (root/name).mkdir(exist_ok=True)
    if subprocess.run(['id','reception-beta'],capture_output=True).returncode:
        run(['useradd','--system','--home-dir',str(root),'--shell','/usr/sbin/nologin','reception-beta'])
    run(['chown','reception-beta:reception-beta',str(root/'data')])
    # Existing image, isolated DB and volume. No shared legacy database.
    pg_password = secrets.token_urlsafe(32)
    pg_env = root/'config/postgres.env'
    pg_env.write_text('POSTGRES_USER=beta\nPOSTGRES_DB=beta\nPOSTGRES_PASSWORD='+pg_password+'\n')
    run(['docker','run','-d','--name','reception-beta-postgres','--restart','unless-stopped',
        '--label','com.docker.compose.project=reception-beta','--memory','256m','--cpus','0.5',
        '--env-file',str(pg_env),'-p','127.0.0.1:15439:5432','-v','reception-beta-postgres:/var/lib/postgresql/data',
        'postgres:16','-c','shared_buffers=32MB','-c','max_connections=30'],capture_output=True)
    for _ in range(30):
        if subprocess.run(['docker','exec','reception-beta-postgres','pg_isready','-U','beta','-d','beta'],capture_output=True).returncode == 0:
            break
        time.sleep(1)
    else:
        raise RuntimeError('PostgreSQL not ready; no traffic switched')
    run(['python3','-m','venv',str(root/'venv')])
    run([str(root/'venv/bin/pip'),'install','--disable-pip-version-check','-q','-r',str(checkout/'requirements.lock')],capture_output=True)
    run([str(root/'venv/bin/pip'),'install','--disable-pip-version-check','--no-deps','-q',str(checkout)],capture_output=True)
    run(['chmod','-R','a+rX',str(root/'venv')])
    env = {'DATABASE_URL':f'postgresql+psycopg://beta:{pg_password}@127.0.0.1:15439/beta',
        'PUBLIC_ORIGIN':'https://www.travlegu.com','COOKIE_PATH':'/__reception_beta/',
        'COOKIE_SECURE':'true','PAID_MODELS_ENABLED':'false','MODEL_PROFILES':'{}','RELEASE_SHA':sha}
    env_path = root/'config/runtime.env'
    env_path.write_text(''.join(k+'='+v+'\n' for k,v in env.items()))
    run(['chown','root:reception-beta',str(env_path)])
    env_path.chmod(0o640)
    run(['chmod','755',str(root),str(root/'config')])
    run([str(root/'venv/bin/python'),'-m','beta.cli','init'],cwd=checkout,env={**os.environ,**env},capture_output=True)
    # Preserve original evidence, but do not install obsolete runtime documents.
    shutil.copytree(checkout/'seed/legacy',root/'data/archive'/sha/'legacy')
    shutil.copytree(checkout/'seed/tibet-v2',root/'data/archive'/sha/'tibet-v2')
    run(['chown','-R','reception-beta:reception-beta',str(root/'data/archive')])
    # Initial operator password goes into protected local/remote delivery file only.
    password = secrets.token_urlsafe(20)
    create_user = "from beta.db import factory,put;from beta.auth import password_hash;import os;_,s=factory();d=s();put(d,'user',{'role':'admin','password':password_hash(os.environ['INITIAL_PASSWORD'])},owner='beta-admin');d.commit()"
    run([str(root/'venv/bin/python'),'-c',create_user],cwd=checkout,env={**os.environ,**env,'INITIAL_PASSWORD':password},capture_output=True)
    run([str(root/'venv/bin/python'),'-m','beta.cli','seed-catalog','--catalog-file',str(checkout/'seed/tibet-v2/catalog.json')],
        cwd=checkout,env={**os.environ,**env},capture_output=True)
    (root/'config/initial-access.json').write_text(json.dumps({'url':'https://www.travlegu.com/__reception_beta/','username':'beta-admin','password':password}))
    (root/'current').symlink_to(checkout)
    # Checkout read permission is required by Nginx and the dedicated service user.
    run(['chmod','-R','a+rX',str(checkout)])
    run(['chmod','755',str(checkout.parent)])
    run(['runuser','-u','reception-beta','--',str(root/'venv/bin/python'),'-c','import fastapi,psycopg,beta.api'],cwd=checkout,capture_output=True)
    for service in ('api','worker'):
        src=checkout/f'deploy/reception-beta-{service}.service'
        shutil.copy2(src,Path('/etc/systemd/system')/src.name)
    run(['systemctl','daemon-reload'])
    run(['systemctl','enable','--now','reception-beta-api','reception-beta-worker'],capture_output=True)
    for _ in range(30):
        try:
            ready=json.load(urllib.request.urlopen('http://127.0.0.1:18019/api/health',timeout=3))
            if ready['ready'] and ready['version']==sha:
                break
        except Exception:
            pass
        time.sleep(1)
    else:
        raise RuntimeError('Beta not ready; existing public routes unchanged')
    site=Path('/etc/nginx/sites-available/travelgu-guilin.conf')
    original=site.read_text()
    assert '/__reception_beta/' not in original
    # Add only to the actual TLS server block, preserving root and existing paths.
    marker='    listen 443 ssl;'
    assert original.count(marker)==1
    (root/'evidence/nginx-before.conf').write_text(original)
    location=(checkout/'deploy/nginx-location.conf').read_text()
    updated=original.replace(marker,marker+'\n'+location,1)
    site.write_text(updated)
    try:
        run(['nginx','-t'],capture_output=True)
        run(['systemctl','reload','nginx'])
    except Exception:
        site.write_text(original)
        run(['nginx','-t'],capture_output=True)
        run(['systemctl','reload','nginx'])
        raise
    evidence={'sha':sha,'checkout':str(checkout),'containers_before':before,'status':'routed_pending_public_acceptance',
        'legacy_stack':'retained','paid_models':False}
    (root/'evidence/bootstrap.json').write_text(json.dumps(evidence,indent=2))
    print(json.dumps(evidence))


if __name__=='__main__':
    main()
