"""Pinned Beta-only release: verified source data, isolated runtime, blue/green API.

Run on the test host from a remotely fetched Git checkout. Source media are data,
never application code. Keep every previous runtime and all post-switch DB writes.
"""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tarfile
import time
from urllib.parse import urljoin
from urllib.request import urlopen, Request


def run(args,timeout=120,**kw):
    return subprocess.run(args,check=True,timeout=timeout,**kw)


def capture(args):return subprocess.check_output(args,text=True,timeout=30)
def sha(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def probe(url,expected=None):
    with urlopen(Request(url,headers={'Cache-Control':'no-cache','Connection':'close'}),timeout=25) as response:
        raw=response.read();ctype=response.headers.get('content-type','');final=response.url
    value=hashlib.sha256(raw).hexdigest()
    if expected and value!=expected:raise RuntimeError('Public content mismatch: '+url)
    if re.search(r'\.(js|css)(?:\?|$)',url) and ('text/html' in ctype or raw.lstrip().startswith(b'<!doctype')):
        raise RuntimeError('Asset returned HTML: '+url)
    return {'url':url,'final':final,'sha256':value,'content_type':ctype,'bytes':len(raw)},raw


def entrances():
    result=[]
    for url in ['http://47.82.3.154/','https://www.travlegu.com/','https://preview.travlegu.com/','https://desk-preview.travlegu.com/']:
        page,raw=probe(url);result.append(page)
        for path in re.findall(r'(?:src|href)=["\']([^"\']+\.(?:js|css)(?:\?[^"\']*)?)["\']',raw.decode('utf-8')):
            resource,_=probe(urljoin(url,path));result.append(resource)
    return result


def main():
    assert capture(['hostname']).strip()=='iZt4n5duosw1toc8qionxnZ'
    root=Path('/opt/reception-beta');checkout=Path(__file__).resolve().parents[1]
    target=capture(['git','-C',str(checkout),'rev-parse','HEAD']).strip()
    assert checkout==root/'releases'/target
    lock=open('/run/lock/reception-beta-deploy.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
    old=(root/'current').resolve();state=json.loads((root/'evidence/runtime.json').read_text())
    assert old.name==state['sha']
    evidence=root/'evidence'/('console-'+target[:8]);evidence.mkdir(mode=0o700,parents=True,exist_ok=True)
    assert not (evidence/'completed.json').exists(),'Release already completed'
    fingerprints={u:capture(['systemctl','show',u,'-p','MainPID','-p','ExecMainStartTimestamp','-p','WorkingDirectory']) for u in (state['api'],state['worker'])}
    containers=json.loads(capture(['docker','inspect',*capture(['docker','ps','-q']).split()]))
    container_fingerprints={c['Name']:[c['Id'],c['Image'],c['State']['StartedAt']] for c in containers}
    (evidence/'containers-before.json').write_text(json.dumps(containers))
    (evidence/'nginx-effective-before.txt').write_text(capture(['nginx','-T']))
    before=entrances();(evidence/'entrances-before.json').write_text(json.dumps(before,indent=2))
    assert shutil.disk_usage(root).free>4*1024**3
    mem=int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:')))
    assert mem>850000,'Insufficient memory for overlapping runtimes'
    web=json.loads((checkout/'web/manifest.json').read_text());old_web=json.loads((old/'web/manifest.json').read_text())
    for p in (old/'web').rglob('*'):
        if p.is_file() and p.relative_to(old/'web').as_posix() not in old_web and p.name!='manifest.json':
            raise RuntimeError('Unmanaged static resource needs explicit preservation: '+str(p))
    for rel,h in old_web.items():
        if rel.startswith('assets/'):assert web.get(rel)==h,'Old client asset missing: '+rel
    for rel,h in web.items():assert sha(checkout/'web'/rel)==h
    env=dict(line.split('=',1) for line in (root/'config/runtime.env').read_text().splitlines() if '=' in line)
    assert '127.0.0.1:15439/beta' in env['DATABASE_URL']
    port=18020 if state['port']==18019 else 18019
    assert json.loads(probe(f"http://127.0.0.1:{state['port']}/api/health")[1])['version']==state['sha']
    venv=root/'venvs'/target
    if not (venv/'bin/python').exists():run([str(root/'venv/bin/python'),'-m','venv',str(venv)])
    with (evidence/'install.log').open('w') as log:
        run([str(venv/'bin/pip'),'install',str(checkout)+'[test]','beautifulsoup4'],timeout=420,stdout=log,stderr=subprocess.STDOUT)
    (evidence/'dependencies.txt').write_text(capture([str(venv/'bin/pip'),'freeze']))
    # Test environment cannot spend or access the operational DB.
    testenv={**os.environ,'PAID_MODELS_ENABLED':'false','BETA_BLOB_ROOT':str(evidence/'test-blobs')}
    with (evidence/'pytest.log').open('w') as log:
        run([str(venv/'bin/python'),'-m','pytest','-q','-p','no:cacheprovider',
             'tests/test_console_api.py','tests/test_console_complete.py','tests/test_catalog_runtime.py',
             'tests/test_catalog_publication.py','tests/test_boundaries.py','tests/test_catalog_material_api.py'],
             cwd=checkout,env=testenv,stdout=log,stderr=subprocess.STDOUT,timeout=600)
    # Immutable source-data receipt staged separately from Git application code.
    incoming=root/'incoming/console-20261208'
    deadline=time.monotonic()+1200
    while not (incoming/'manifest.json').exists():
        if time.monotonic()>deadline:raise RuntimeError('Source transfer incomplete; old service unchanged')
        time.sleep(2)
    manifest=json.loads((incoming/'manifest.json').read_text())
    for filename,entry in manifest.items():assert sha(incoming/filename)==entry['sha256']
    blobroot=root/'data/blobs';blobroot.mkdir(parents=True,exist_ok=True);run(['chown','reception-beta:reception-beta',str(blobroot)])
    with tarfile.open(incoming/'blobs.tar') as archive:
        for member in archive:
            assert member.isfile() and re.fullmatch('[0-9a-f]{64}',member.name)
            data=archive.extractfile(member).read();assert hashlib.sha256(data).hexdigest()==member.name
            dest=blobroot/member.name
            if not dest.exists():dest.write_bytes(data);dest.chmod(0o644)
            else:assert sha(dest)==member.name
    profiles=json.loads(env['MODEL_PROFILES']);assert profiles['flash']['model']=='deepseek-flash'
    env.update(RELEASE_SHA=target,BETA_BLOB_ROOT=str(blobroot),MODEL_PROFILES=json.dumps({'flash':profiles['flash']},separators=(',',':')))
    envpath=root/'config'/('console-'+target[:8]+'.env');envpath.write_text(''.join(k+'='+v+'\n' for k,v in env.items()));envpath.chmod(0o640)
    run(['chown','root:reception-beta',str(envpath)])
    appenv={**os.environ,**env,'PYTHONPATH':str(checkout)}
    run([str(venv/'bin/python'),'-c',"from beta.db import factory,Job;from sqlalchemy import select,func;_,S=factory();d=S();assert d.scalar(select(func.count()).select_from(Job).where(Job.status.in_(['running','queued','scheduled'])))==0"],cwd=checkout,env=appenv)
    backup=root/'backups'/('console-'+target[:8]);backup.mkdir(mode=0o700,exist_ok=True)
    with (backup/'database.dump').open('wb') as f:run(['docker','exec','reception-beta-postgres','pg_dump','-U','beta','-d','beta','-Fc'],stdout=f)
    (backup/'database.dump').chmod(0o600)
    # Verify restoration into a separate database; never restore over live data.
    restore_db='verify_'+target[:12]
    run(['docker','exec','reception-beta-postgres','createdb','-U','beta',restore_db])
    try:
        with (backup/'database.dump').open('rb') as f:run(['docker','exec','-i','reception-beta-postgres','pg_restore','-U','beta','-d',restore_db,'--exit-on-error'],stdin=f,timeout=180)
        restored=capture(['docker','exec','reception-beta-postgres','psql','-U','beta','-d',restore_db,'-Atc','select count(*) from records'])
        original=capture(['docker','exec','reception-beta-postgres','psql','-U','beta','-d','beta','-Atc','select count(*) from records'])
        assert restored==original
    finally:run(['docker','exec','reception-beta-postgres','dropdb','-U','beta',restore_db])
    shutil.copy2(root/'config/runtime.env',backup/'runtime.env');(backup/'runtime.env').chmod(0o600)
    (backup/'runtime.json').write_text(json.dumps(state));(backup/'receipt.json').write_text(json.dumps({'database_sha256':sha(backup/'database.dump'),'restored_records':int(restored)}))
    with (evidence/'data-install.json').open('w') as f:
        run([str(venv/'bin/python'),str(checkout/'scripts/install_console_bundle.py'),str(incoming/'bundle.json')],cwd=checkout,env=appenv,stdout=f)
    with (evidence/'budget-allocation.json').open('w') as f:
        run([str(venv/'bin/python'),str(checkout/'scripts/apply_reserved_budget.py'),str(incoming/'budget-allocation.json')],cwd=checkout,env=appenv,stdout=f)
    run(['chmod','-R','a+rX',str(checkout),str(venv)])
    units={}
    for component in ('api','worker'):
        name='reception-beta-'+component+'-'+target[:8];units[component]=name
        text=(checkout/f'deploy/reception-beta-{component}.service').read_text().replace('WorkingDirectory=/opt/reception-beta/current','WorkingDirectory='+str(checkout)).replace('EnvironmentFile=/opt/reception-beta/config/runtime.env','EnvironmentFile='+str(envpath)).replace('/opt/reception-beta/venv/',str(venv)+'/').replace('--port 18019','--port '+str(port)).replace('MemoryMax=240M','MemoryMax=512M').replace('MemoryMax=280M','MemoryMax=512M')
        if component=='api':text=text.replace('uvicorn beta.api:create_app','uvicorn --app-dir '+str(checkout)+' beta.api:create_app')
        Path('/etc/systemd/system',name+'.service').write_text(text)
    run(['systemctl','daemon-reload']);run(['systemctl','start',units['api']])
    for _ in range(40):
        try:
            if json.loads(probe(f'http://127.0.0.1:{port}/api/health')[1])['version']==target:break
        except Exception:pass
        time.sleep(1)
    else:raise RuntimeError('New API not ready; old traffic preserved')
    site=Path('/etc/nginx/sites-available/travelgu-guilin.conf');original_site=site.read_text()
    needle=f"proxy_pass http://127.0.0.1:{state['port']}/api/;";assert original_site.count(needle)==1
    assert (root/'current').resolve()==old
    for u,fingerprint in fingerprints.items():assert capture(['systemctl','show',u,'-p','MainPID','-p','ExecMainStartTimestamp','-p','WorkingDirectory'])==fingerprint
    api_block=re.search(r'location /__reception_beta/api/ \{[^}]+\}',original_site).group(0)
    assert any('client_max_body_size '+v+';' in api_block for v in ('2m','100m'))
    new_block=api_block.replace(needle,f'proxy_pass http://127.0.0.1:{port}/api/;').replace('client_max_body_size 2m;','client_max_body_size 100m;')
    new_site=original_site.replace(api_block,new_block)
    (evidence/'nginx-before.conf').write_text(original_site)
    switched=False
    try:
        run(['systemctl','start',units['worker']]);run(['systemctl','is-active','--quiet',units['worker']])
        candidate=root/('next-'+target[:8]);candidate.symlink_to(checkout);os.replace(candidate,root/'current')
        site.write_text(new_site);run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx']);switched=True
        for _ in range(30):
            if json.loads(probe('https://www.travlegu.com/__reception_beta/api/health?version='+target)[1])['version']==target:break
            time.sleep(.5)
        else:raise RuntimeError('Public API did not converge')
        for rel,h in web.items():probe('https://www.travlegu.com/__reception_beta/'+rel,h)
        probe('https://www.travlegu.com/__reception_beta/products/test',web['index.html'])
        after=entrances();assert [(v['url'],v['sha256']) for v in before]==[(v['url'],v['sha256']) for v in after]
        (evidence/'entrances-after.json').write_text(json.dumps(after,indent=2))
        current_containers=json.loads(capture(['docker','inspect',*capture(['docker','ps','-q']).split()]))
        assert container_fingerprints=={c['Name']:[c['Id'],c['Image'],c['State']['StartedAt']] for c in current_containers}
    except Exception:
        rollback=root/('rollback-'+target[:8]);rollback.symlink_to(old);os.replace(rollback,root/'current')
        site.write_text(original_site);run(['nginx','-t'],capture_output=True);run(['systemctl','reload','nginx'])
        run(['systemctl','stop',units['worker'],units['api']],timeout=240)
        assert json.loads(probe('https://www.travlegu.com/__reception_beta/api/health')[1])['version']==state['sha']
        (evidence/'failed.json').write_text(json.dumps({'restored':state['sha'],'new_data_retained':True,'switched':switched}))
        raise
    # SIGTERM asks each worker/API to drain; systemd units allow the full grace.
    run(['systemctl','stop',state['worker']],timeout=240);run(['systemctl','stop',state['api']],timeout=240)
    run(['systemctl','disable',state['worker'],state['api']],capture_output=True)
    run(['systemctl','enable',units['worker'],units['api']],capture_output=True)
    newstate={'sha':target,'port':port,**units,'previous':state,'status':'cutover_verified','data_receipt':'console-'+target[:8]}
    (root/'evidence/runtime.json').write_text(json.dumps(newstate,indent=2))
    # Canonical config follows the active runtime only after verified cutover.
    shutil.copy2(envpath,root/'config/runtime.env')
    (evidence/'completed.json').write_text(json.dumps(newstate,indent=2));print(json.dumps(newstate))


if __name__=='__main__':main()
