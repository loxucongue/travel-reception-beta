"""Bounded read-only chunk export; avoids legacy SSH window stalls on large streams."""
import base64,hashlib,json,shlex,threading
from concurrent.futures import ThreadPoolExecutor,as_completed
from pathlib import Path
from source_business_inventory import connect_source

root=Path('private/material-blobs');root.mkdir(parents=True,exist_ok=True)
manifest=Path('private/material-export-manifest.json');items=json.loads(manifest.read_text(encoding='utf8'))
unique={m['sha256']:m for m in items if m['available']};pending=[]
for sha,m in unique.items():
    p=root/sha
    if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest()!=sha:pending.append(m)
local=threading.local();connections=[];lock=threading.Lock()
source="import sys,json,base64;from pathlib import Path;m=json.load(sys.stdin);p=Path(m['path']).resolve();assert p.is_relative_to('/opt/china2go-ai') and p.is_file();f=p.open('rb');f.seek(m['offset']);sys.stdout.write(base64.b64encode(f.read(m['length'])).decode())"

def copy(m):
    if not getattr(local,'connection',None):
        local.connection=connect_source()
        with lock:connections.append(local.connection)
    c=local.connection;p=root/(m['sha256']+'.partial')
    # A partial file is reused only after a full final hash verifies it.
    with p.open('wb') as target:
        for offset in range(0,m['bytes'],512*1024):
            length=min(512*1024,m['bytes']-offset)
            stdin,out,err=c.exec_command('nice -n 10 python3 -c '+shlex.quote(source),timeout=60)
            stdin.write(json.dumps({'path':m['source_path'],'offset':offset,'length':length}));stdin.flush();stdin.channel.shutdown_write()
            data=out.read();error=err.read()
            if out.channel.recv_exit_status():raise RuntimeError(error.decode()[:150])
            chunk=base64.b64decode(data,validate=True);assert len(chunk)==length
            target.write(chunk);target.flush()
    assert hashlib.sha256(p.read_bytes()).hexdigest()==m['sha256']
    p.replace(root/m['sha256']);return m['id']

try:
    with ThreadPoolExecutor(max_workers=4) as executor:
        futures=[executor.submit(copy,m) for m in pending]
        for i,f in enumerate(as_completed(futures)):
            print('Verified',i+1,'/',len(pending),f.result(),flush=True)
finally:
    for c in connections:c.close()
for m in items:
    if m['available']:
        assert hashlib.sha256((root/m['sha256']).read_bytes()).hexdigest()==m['sha256'];m['local_blob']=m['sha256']
manifest.write_text(json.dumps(items,ensure_ascii=False,indent=2),encoding='utf8')
print('COMPLETE',len(unique),flush=True)
