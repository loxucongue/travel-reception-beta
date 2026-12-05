"""Dated read-only production source snapshot; no customer records or credentials."""
import base64, hashlib, json, sys, shlex, time, zlib
from datetime import datetime, timezone
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.source_business_inventory import connect_source

def read_snapshot(channel, seconds=60, max_bytes=8*1024*1024):
    """Drain both SSH streams within an absolute deadline and bounded size."""
    deadline=time.monotonic()+seconds
    chunks=[];total=0;error_bytes=0
    try:
        while True:
            if time.monotonic()>=deadline:
                raise TimeoutError('Snapshot command exceeded absolute deadline')
            if channel.recv_ready():
                chunk=channel.recv(65536);total+=len(chunk)
                if total>max_bytes:raise ValueError('Snapshot output exceeded size limit')
                chunks.append(chunk)
            if channel.recv_stderr_ready():
                error_bytes+=len(channel.recv_stderr(65536))
                if error_bytes>max_bytes:raise ValueError('Snapshot diagnostics exceeded size limit')
            if channel.eof_received and channel.exit_status_ready() and not channel.recv_ready() and not channel.recv_stderr_ready():
                if channel.recv_exit_status():raise RuntimeError('Snapshot remote command failed')
                return b''.join(chunks)
            time.sleep(.01)
    finally:
        channel.close()


def main():
    expected=json.loads(Path('private/business-inventory.json').read_text(encoding='utf8'))['hostname']
    remote=r'''
import socket,sqlite3,json,base64,hashlib,zlib,sys
from pathlib import Path
assert socket.gethostname()==EXPECTED
roots=['/opt/china2go-ai/data/knowledge/china2go','/opt/china2go-ai/backend/data/route-packages','/opt/china2go-ai/businesses/china2go/knowledge']
files=[]
for i,base in enumerate(roots):
 for p in Path(base).rglob('*'):
  if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.md','.txt','.json','.csv'):
   b=p.read_bytes();files.append({'path':str(i)+'/'+p.relative_to(base).as_posix(),'source':str(p),'sha256':hashlib.sha256(b).hexdigest(),'data':base64.b64encode(b).decode()})
db=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True);db.row_factory=sqlite3.Row
row=db.execute("select value from app_settings where key='route_reception_config'").fetchone()
published=[dict(r) for r in db.execute('select s.id source_id,s.name,s.status,s.ai_enabled,s.runtime_scope,r.id revision_id,r.title,r.content,r.content_hash,r.published_at from web_knowledge_sources s join web_knowledge_revisions r on r.id=s.published_revision_id order by s.id')]
data=json.dumps({'hostname':socket.gethostname(),'files':files,'route_reception_config':json.loads(row[0]) if row else None,'published_sources':published}).encode()
sys.stdout.buffer.write(zlib.compress(data))
'''.replace('EXPECTED',repr(expected))
    with connect_source() as client:
        inp,out,err=client.exec_command('python3 -c '+shlex.quote(remote),timeout=60)
        raw=read_snapshot(out.channel)
    data=json.loads(zlib.decompress(raw));stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
    target=Path('private/production-snapshots')/stamp;target.mkdir(parents=True,exist_ok=False)
    for f in data['files']:
        dest=target/'files'/f['path'];assert dest.resolve().is_relative_to(target.resolve())
        b=base64.b64decode(f.pop('data'));assert hashlib.sha256(b).hexdigest()==f['sha256']
        dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(b);f['bytes']=len(b)
    data['captured_at_utc']=stamp
    (target/'manifest.json').write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf8')
    old={x['source']:x['sha256'] for x in json.loads(Path('seed/manifest.json').read_text(encoding='utf8'))['files']}
    report={'snapshot':str(target),'files':len(data['files']),'new_or_changed':[f['source'] for f in data['files'] if old.get(f['source'])!=f['sha256']], 'published_sources':len(data['published_sources']), 'config_sections':list(data['route_reception_config'] or {}),'converted':False}
    (target/'summary.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8');print(json.dumps(report,ensure_ascii=False))
if __name__=='__main__':
    if '--worker' in sys.argv:
        main()
    else:
        import subprocess
        report=Path('private/production-snapshot-attempt.json')
        try:
            run=subprocess.run([sys.executable,__file__,'--worker'],capture_output=True,text=True,
                               encoding='utf8',timeout=150)
            result={'status':'complete' if run.returncode==0 else 'failed','exit_code':run.returncode,
                    'checked_at':datetime.now(timezone.utc).isoformat()}
            if run.returncode==0:print(run.stdout)
            else:result['error_type']='source_read_failed'
        except subprocess.TimeoutExpired:
            result={'status':'failed','error_type':'total_timeout','limit_seconds':150,
                    'checked_at':datetime.now(timezone.utc).isoformat()}
        report.parent.mkdir(parents=True,exist_ok=True)
        report.write_text(json.dumps(result,indent=2),encoding='utf8')
        print(json.dumps(result));sys.exit(0 if result['status']=='complete' else 1)
