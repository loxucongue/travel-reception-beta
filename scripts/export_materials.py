"""Copy only business catalogue media; immutable hash-addressed files, no messages."""
import hashlib,json,shlex
from pathlib import Path
from source_business_inventory import connect_source

catalog=json.loads(Path('seed/catalog.json').read_text(encoding='utf8'))
bundle=json.loads(Path('private/deployed-business-bundle.json').read_text(encoding='utf8'))
keys={k for r in catalog['routes'] for k in r['material_ids']}
keys.update(k for rule in bundle['config']['material_rules'] for k in rule.get('asset_keys',[]))
source=r'''
import json,sys,sqlite3,hashlib
from pathlib import Path
keys=set(json.load(sys.stdin));d=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True);d.row_factory=sqlite3.Row
assets=[dict(r) for r in d.execute('select * from material_assets order by knowledge_version_id,id')]
chosen={a['asset_key']:a for a in assets if a['asset_key'] in keys};result=[]
for key in sorted(keys):
 if key not in chosen:result.append({'id':key,'available':False,'error':'asset mapping missing'});continue
 a=chosen[key];meta=json.loads(a['metadata_json'] or '{}');path=Path(a['source_path'])
 if not path.is_absolute() or not path.is_file():
  mid=meta.get('stored_media_id');m=d.execute('select storage_path from stored_media where id=?',(mid,)).fetchone() if mid else None
  if m:path=Path(m[0])
 if not path.is_absolute():path=Path('/opt/china2go-ai/backend')/path
 path=path.resolve();r={'id':key,'title':a['display_name'],'metadata':meta,'source_asset_id':a['id'],'source_version_id':a['knowledge_version_id'],'source_hash':a['file_hash'],'source_path':str(path),'available':False}
 if not path.is_relative_to('/opt/china2go-ai') or not path.is_file():r['error']='source file unavailable or outside approved source root'
 else:
  r.update(bytes=path.stat().st_size,sha256=hashlib.sha256(path.read_bytes()).hexdigest(),suffix=path.suffix)
  if r['source_hash'] and r['sha256']!=r['source_hash']:r['error']='source hash mismatch'
  else:r['available']=True
 result.append(r)
print(json.dumps(result,ensure_ascii=False))
'''
root=Path('private/material-blobs');root.mkdir(parents=True,exist_ok=True)
with connect_source() as c:
    stdin,out,err=c.exec_command('nice -n 10 python3 -c '+shlex.quote(source),timeout=180)
    stdin.write(json.dumps(sorted(keys)));stdin.channel.shutdown_write()
    value,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:300])
    materials=json.loads(value)
    assert sum(m.get('bytes',0) for m in materials)<2*1024**3,'Unexpected source size; inspect before transfer'
    Path('private/material-export-manifest.json').write_text(value,encoding='utf8')
    with c.open_sftp() as sftp:
        sftp.get_channel().settimeout(45)
        for index,m in enumerate(materials):
            if not m['available']:continue
            destination=root/m['sha256']
            if not destination.exists():
                temporary=root/(m['sha256']+'.partial')
                sftp.get(m['source_path'],str(temporary))
                assert hashlib.sha256(temporary.read_bytes()).hexdigest()==m['sha256']
                temporary.replace(destination)
            assert hashlib.sha256(destination.read_bytes()).hexdigest()==m['sha256']
            m['local_blob']=m['sha256']
            if index%20==0:print('Verified material',index+1,'of',len(materials),flush=True)
Path('private/material-export-manifest.json').write_text(json.dumps(materials,ensure_ascii=False,indent=2),encoding='utf8')
print(json.dumps({'references':len(materials),'verified':sum(bool(m.get('local_blob')) for m in materials),'unavailable':[m['id'] for m in materials if not m['available']]},ensure_ascii=False))
