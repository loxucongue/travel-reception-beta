import hashlib
import json
from pathlib import Path
import shutil

source=Path('private/legacy-latest')
target=Path('seed/legacy')
manifest=json.loads(Path('private/legacy-manifest.json').read_text(encoding='utf8'))
for item in manifest:
    p=source/item['relative']
    assert p.resolve().is_relative_to(source.resolve())
    assert hashlib.sha256(p.read_bytes()).hexdigest()==item['sha256']
    dest=target/item['relative']
    dest.parent.mkdir(parents=True,exist_ok=True)
    shutil.copy2(p,dest)
Path('seed/manifest.json').write_text(json.dumps({'source_host':'47.84.62.157','export_date':'2026-11-25','status':'raw candidates; not accepted product knowledge','files':manifest},ensure_ascii=False,indent=2),encoding='utf8')
print('Packaged',len(manifest),'source files; no chat history or channel credentials')
