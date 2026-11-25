"""Export deployed route configuration and referenced business media, read-only."""
import json,hashlib,shlex
from pathlib import Path
from source_business_inventory import connect_source

source=r'''
import sqlite3,json,hashlib
from pathlib import Path
d=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True);d.row_factory=sqlite3.Row
row=d.execute('select value from app_settings where key=?',('route_reception_config',)).fetchone()
config=json.loads(row[0]);ids=set()
def collect(v):
 if isinstance(v,dict):
  for k,x in v.items():
   if k=='media_id' and str(x).isdigit():ids.add(int(x))
   else:collect(x)
 elif isinstance(v,list):
  for x in v:collect(x)
collect(config.get('material_rules',[]))
assets=[dict(r) for r in d.execute('select * from material_assets')]
versions=[dict(r) for r in d.execute('select id,version_key,status,content_hash from knowledge_versions')]
media=[]
for id in ids:
 r=d.execute('select id,original_name,media_type,mime_type,file_size,storage_path from stored_media where id=?',(id,)).fetchone()
 if r:media.append(dict(r))
print(json.dumps({'source':'China2Go deployed app_settings.route_reception_config','config':config,'media':media,'assets':assets,'knowledge_versions':versions},ensure_ascii=False))
'''
with connect_source() as c:
    _,out,err=c.exec_command('python3 -c '+shlex.quote(source),timeout=60)
    data,error=out.read().decode(),err.read().decode()
    if out.channel.recv_exit_status():raise RuntimeError(error[:300])
    bundle=json.loads(data)
    Path('private/deployed-business-bundle.json').write_text(data,encoding='utf8')
    print(json.dumps({'assets':len(bundle['assets']),'versions':bundle['knowledge_versions'],'asset_sample':bundle['assets'][:1]},ensure_ascii=False))
