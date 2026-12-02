"""Read-only bounded event export for offline lifecycle replay. Private output only."""
import json,sys,shlex,zlib,base64,hashlib
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from scripts.source_business_inventory import connect_source

def main():
 out=Path('private/lifecycle-20261202');out.mkdir(exist_ok=True)
 code=r'''
import sqlite3,json,socket,zlib,base64
assert socket.gethostname()=='iZt4n729nx7wezpcx0v6z1Z'
d=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True,timeout=5);d.row_factory=sqlite3.Row
d.execute('begin')
rows=[dict(r) for r in d.execute('select id,chatwoot_conversation_id from conversation_states order by id')]
messages=[dict(r) for r in d.execute('select id,conversation_state_id,chatwoot_message_id,direction,private,content_type,content,status,created_at,attribution,attachments from message_events order by id')]
# Never export channel access URLs or sender/contact profiles.
for m in messages:
 a=m.pop('attachments');
 try:a=json.loads(a) if isinstance(a,str) else a
 except ValueError:a=[]
 m['attachment_count']=len(a or [])
result={'conversations':rows,'messages':messages,'source':'production_local_event_store','snapshot_consistent':True}
print(base64.b64encode(zlib.compress(json.dumps(result,ensure_ascii=False).encode())).decode())
'''
 with connect_source() as c:
  _,stdout,stderr=c.exec_command('python3 -c '+shlex.quote(code),timeout=90)
  raw=stdout.read()
  if stdout.channel.recv_exit_status():raise RuntimeError('Read-only lifecycle export failed')
 blob=zlib.decompress(base64.b64decode(raw));data=json.loads(blob)
 (out/'source-private.json').write_bytes(blob)
 summary={'conversations':len(data['conversations']),'messages':len(data['messages']),'sha256':hashlib.sha256(blob).hexdigest(),'source':data['source'],'platform_completeness':'not_verified','paid_calls':0}
 (out/'inventory.json').write_text(json.dumps(summary,indent=2),encoding='utf8');print(json.dumps(summary))
if __name__=='__main__':main()
