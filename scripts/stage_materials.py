"""Stage immutable source assets only, never application code or customer messages."""
import hashlib,json,shlex
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from test_host import connect,command

root=Path('private/material-blobs')
items=json.loads(Path('seed/materials.json').read_text(encoding='utf8'))
blobs={x['sha256']:x['bytes'] for x in items}
assert all(x['available'] for x in items)
remote='/opt/reception-beta/data/blobs'
with connect() as c:
    command(c,'install -d -m 750 -o reception-beta -g reception-beta '+remote)
    existing=json.loads(command(c,"python3 -c "+shlex.quote("import pathlib,json,hashlib; p=pathlib.Path('/opt/reception-beta/data/blobs'); print(json.dumps({x.name:hashlib.sha256(x.read_bytes()).hexdigest() for x in p.iterdir() if x.is_file() and len(x.name)==64}))")))
pending=[(index,sha,size) for index,(sha,size) in enumerate(blobs.items(),1) if existing.get(sha)!=sha]
def stage(group):
  with connect() as c:
    sftp=c.open_sftp();sftp.get_channel().settimeout(90)
    for index,sha,size in group:
        assert len(sha)==64 and all(x in '0123456789abcdef' for x in sha)
        source=root/sha
        assert source.stat().st_size==size and hashlib.sha256(source.read_bytes()).hexdigest()==sha
        target=remote+'/'+sha;partial=target+'.partial'
        sftp.put(str(source),partial)
        verify="import hashlib,os;from pathlib import Path;p=Path("+repr(partial)+");assert p.stat().st_size=="+str(size)+";assert hashlib.sha256(p.read_bytes()).hexdigest()=="+repr(sha)+";p.chmod(0o640);os.chown(p, __import__('pwd').getpwnam('reception-beta').pw_uid,__import__('grp').getgrnam('reception-beta').gr_gid);os.replace(p,"+repr(target)+")"
        command(c,'python3 -c '+shlex.quote(verify))
        print('Verified remote blob',index,'/',len(blobs),flush=True)
    sftp.close()
with ThreadPoolExecutor(max_workers=4) as pool:
    list(pool.map(stage,[pending[i::4] for i in range(4)]))
print('COMPLETE',len(blobs))
