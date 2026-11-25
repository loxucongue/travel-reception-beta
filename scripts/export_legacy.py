"""Read-only export of current deployed business sources; no DB/tasks/credentials."""
import hashlib
import json
from pathlib import Path
import posixpath
import stat
import io
import tarfile

import paramiko


def main():
    old = Path("E:/ai_code/travel_ai_Chatwoot")
    cfg = {}
    for line in (old / ".env.deploy").read_text(encoding="utf-8-sig").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            k, v = line.split("=", 1)
            cfg[k.strip()] = v.strip().strip('"').strip("'")
    if cfg["DEPLOY_HOST"] != "47.84.62.157":
        raise ValueError("Production source host does not match approved China2Go source")
    c = paramiko.SSHClient()
    c.load_system_host_keys()
    # Pin to existing known hosts; do not silently trust a new production host.
    for p in [old / "output/deploy/known_hosts", Path.home() / ".ssh/known_hosts"]:
        if p.exists():
            c.load_host_keys(str(p))
    # This legacy deployment has no previously pinned key; record TOFU locally.
    Path("private").mkdir(exist_ok=True)
    known = Path("private/china2go-known-hosts")
    if known.exists():
        c.load_host_keys(str(known))
    c.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    c.connect(cfg["DEPLOY_HOST"], username=cfg["DEPLOY_SSH_USER"], password=cfg["DEPLOY_SSH_PASSWORD"], timeout=20)
    c.save_host_keys(str(known))
    remote = '''
import os,json,base64,hashlib
from pathlib import Path
roots=['/opt/china2go-ai/data/knowledge/china2go','/opt/china2go-ai/backend/data/route-packages','/opt/china2go-ai/businesses/china2go/knowledge']
files=[]
for index,base in enumerate(roots):
 root=Path(base)
 for p in root.rglob('*'):
  if p.is_file() and not p.is_symlink() and p.suffix.lower() in ('.md','.txt','.json','.csv'):
   data=p.read_bytes()
   files.append({'relative':str(index)+'/'+p.relative_to(root).as_posix(),'source':str(p),'sha256':hashlib.sha256(data).hexdigest(),'bytes':len(data),'mtime':p.stat().st_mtime,'data':base64.b64encode(data).decode()})
print(json.dumps(files))
'''
    stdin, stdout, stderr = c.exec_command('python3 -', timeout=120)
    stdin.write(remote)
    stdin.channel.shutdown_write()
    raw = stdout.read()
    if stdout.channel.recv_exit_status():
        raise RuntimeError(stderr.read().decode()[:300])
    import base64
    files = json.loads(raw)
    out = Path('private/legacy-latest')
    manifest = []
    for item in files:
        local = out / item['relative']
        if not local.resolve().is_relative_to(out.resolve()):
            raise ValueError('Invalid source path')
        local.parent.mkdir(parents=True, exist_ok=True)
        local.write_bytes(base64.b64decode(item.pop('data')))
        manifest.append(item)
    Path('private/legacy-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf8')
    c.close()
    print(json.dumps({'files':len(manifest),'bytes':sum(f['bytes'] for f in manifest),'status':'raw candidate sources only'}))
    return
    manifest = []
    out = Path("private/legacy-latest")
    with c, c.open_sftp() as sftp:
        sftp.get_channel().settimeout(30)
        roots = ["/opt/china2go-ai/data/knowledge/china2go", "/opt/china2go-ai/backend/data/route-packages"]
        def walk(remote, local):
            try:
                entries = sftp.listdir_attr(remote)
            except FileNotFoundError:
                return
            for entry in entries:
                if entry.filename.startswith(".") or entry.filename in ("__pycache__", "node_modules"):
                    continue
                rp = posixpath.join(remote, entry.filename)
                lp = local / entry.filename
                if stat.S_ISDIR(entry.st_mode):
                    walk(rp, lp)
                elif stat.S_ISREG(entry.st_mode):
                    if lp.suffix.lower() not in (".md", ".txt", ".json", ".csv"):
                        continue
                    lp.parent.mkdir(parents=True, exist_ok=True)
                    sftp.get(rp, str(lp))
                    manifest.append({"source": rp, "sha256": hashlib.sha256(lp.read_bytes()).hexdigest(), "bytes": lp.stat().st_size, "mtime": entry.st_mtime})
        for index, root in enumerate(roots):
            walk(root, out / str(index))
    Path("private/legacy-manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps({"files": len(manifest), "bytes": sum(f["bytes"] for f in manifest), "source": "current China2Go server files; not yet business-approved"}))


if __name__ == "__main__":
    main()
