"""Run on verified test host. Archive only the authorized Chatwoot test unit."""
from datetime import datetime, timezone
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tarfile


def run(args, **kwargs):
    return subprocess.run(args, check=True, timeout=180, **kwargs)


assert subprocess.check_output(['hostname'], text=True).strip() == 'iZt4n5duosw1toc8qionxnZ'
lock = open('/run/lock/reception-beta-deploy.lock', 'w')
fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
os.umask(0o077)
root = Path('/opt/reception-beta/backups') / datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
root.mkdir(parents=True)
names = ['chatwoot-test-rails-1', 'chatwoot-test-sidekiq-1', 'chatwoot-test-postgres-1', 'chatwoot-test-redis-1']
inventory = json.loads(subprocess.check_output(['docker', 'inspect', *names], text=True))
for c in inventory:
    assert c['Config']['Labels']['com.docker.compose.project'] == 'chatwoot-test'
(root / 'containers.json').write_text(json.dumps(inventory))
(root / 'nginx.txt').write_text(subprocess.run(['nginx', '-T'], capture_output=True, text=True, check=True).stdout)
with (root / 'chatwoot.dump').open('wb') as stream:
    run(['docker', 'exec', 'chatwoot-test-postgres-1', 'pg_dump', '-U', 'chatwoot', '-d', 'chatwoot_test', '-Fc'], stdout=stream)
# Verify a real restore, not merely that the dump file exists.
temporary = 'beta_restore_verify_' + datetime.now().strftime('%H%M%S')
run(['docker', 'exec', 'chatwoot-test-postgres-1', 'createdb', '-U', 'chatwoot', temporary], capture_output=True)
try:
    with (root / 'chatwoot.dump').open('rb') as stream:
        run(['docker', 'exec', '-i', 'chatwoot-test-postgres-1', 'pg_restore', '-U', 'chatwoot', '-d', temporary, '--exit-on-error', '--no-owner'], stdin=stream, capture_output=True)
    count = subprocess.check_output(['docker','exec','chatwoot-test-postgres-1','psql','-U','chatwoot','-d',temporary,'-Atc',"select count(*) from information_schema.tables where table_schema='public'"],text=True).strip()
    assert int(count) > 20
finally:
    run(['docker','exec','chatwoot-test-postgres-1','dropdb','-U','chatwoot',temporary],capture_output=True)
with tarfile.open(root / 'files.tar.gz', 'w:gz') as tar:
    tar.add('/opt/chatwoot-test', arcname='chatwoot-test', filter=lambda info: None if any(x in Path(info.name).parts for x in ('.venv','venv','__pycache__')) else info)
    tar.add('/var/lib/docker/volumes/chatwoot-test_storage/_data', arcname='attachments')
    tar.add('/etc/systemd/system/chatwoot-test-integration.service', arcname='chatwoot-test-integration.service')
with tarfile.open(root / 'files.tar.gz') as tar:
    assert 'chatwoot-test/compose.yaml' in tar.getnames()
manifest = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in root.iterdir() if p.is_file()}
(root / 'manifest.json').write_text(json.dumps({'files':manifest,'database_restore_verified':True,'restored_table_count':int(count)}))
print(json.dumps({'backup':str(root),'database_restore_verified':True,'files':list(manifest)}))
