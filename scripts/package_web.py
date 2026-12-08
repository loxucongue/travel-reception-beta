import hashlib
import json
from pathlib import Path
import shutil
import subprocess

# Never package a previous dist after a failed build.
subprocess.run([shutil.which('npm.cmd') or shutil.which('npm'),'run','build'],cwd='frontend',check=True,timeout=120)

source=Path('frontend/dist').resolve()
target=Path('web').resolve()
assert source.is_dir() and (source/'index.html').is_file()
target.mkdir(exist_ok=True)
# Keep previous hashed assets for already-open clients. Never clean unrelated directories.
shutil.copytree(source,target,dirs_exist_ok=True)
# Git normalizes text when moving Windows builds to Linux. Hash the exact
# bytes that will be delivered, not a platform-specific CRLF index page.
for built in source.rglob('*'):
    if built.is_file() and built.suffix.lower() in ('.html','.js','.css','.json'):
        packaged=target/built.relative_to(source)
        packaged.write_bytes(packaged.read_bytes().replace(b'\r\n',b'\n'))
manifest={p.relative_to(target).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in target.rglob('*') if p.is_file() and p.name!='manifest.json'}
(target/'manifest.json').write_text(json.dumps(manifest,indent=2))
print('Packaged web artifacts:',len(manifest))
