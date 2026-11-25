"""Resume first-install routing after fixing verified runtime file permissions.
Never changes running application code, other upstreams or legacy services.
"""
import fcntl
import hashlib
import json
from pathlib import Path
import subprocess
import urllib.request

assert subprocess.check_output(['hostname'],text=True).strip()=='iZt4n5duosw1toc8qionxnZ'
lock=open('/run/lock/reception-beta-deploy.lock','w');fcntl.flock(lock,fcntl.LOCK_EX|fcntl.LOCK_NB)
root=Path('/opt/reception-beta')
current=(root/'current').resolve()
assert current.is_relative_to(root/'releases')
sha=subprocess.check_output(['git','rev-parse','HEAD'],cwd=current,text=True).strip()
ready=json.load(urllib.request.urlopen('http://127.0.0.1:18019/api/health',timeout=5))
assert ready['ready'] and ready['version']==sha
for rel,expected in json.loads((current/'web/manifest.json').read_text()).items():
    assert hashlib.sha256((current/'web'/rel).read_bytes()).hexdigest()==expected
site=Path('/etc/nginx/sites-available/travelgu-guilin.conf')
original=site.read_text()
assert '/__reception_beta/' not in original
marker='    listen 443 ssl;';assert original.count(marker)==1
(root/'evidence/nginx-before.conf').write_text(original)
site.write_text(original.replace(marker,marker+'\n'+(current/'deploy/nginx-location.conf').read_text(),1))
try:
    subprocess.run(['nginx','-t'],check=True,capture_output=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
except Exception:
    site.write_text(original)
    subprocess.run(['nginx','-t'],check=True,capture_output=True)
    subprocess.run(['systemctl','reload','nginx'],check=True)
    raise
result={'sha':sha,'status':'routed_pending_public_acceptance','legacy_stack':'retained','recovery':'venv read/execute permission corrected; no previous user route switched on failed preflight'}
(root/'evidence/bootstrap.json').write_text(json.dumps(result,indent=2))
print(json.dumps(result))
