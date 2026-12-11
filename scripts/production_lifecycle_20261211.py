"""Bounded read-only production capture. Private data never enters Git."""
import argparse,hashlib,json,shlex,sys,zlib
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.source_business_inventory import connect_source
from scripts.snapshot_production_sources import read_snapshot
OUT=ROOT/'private/lifecycle-20261211'
PREAMBLE="""import sqlite3,socket,json,zlib,sys,os
assert socket.gethostname()=='iZt4n729nx7wezpcx0v6z1Z'
d=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True,timeout=5)
d.row_factory=sqlite3.Row
d.execute('pragma query_only=on')
"""

def query(code):
    with connect_source() as c:
        _,out,_=c.exec_command('python3 -c '+shlex.quote(PREAMBLE+code),timeout=45)
        return read_snapshot(out.channel,seconds=60,max_bytes=24*1024*1024)

def inventory():
    OUT.mkdir(exist_ok=True)
    raw=query("""print(json.dumps({'hostname':socket.gethostname(),'db':os.path.realpath('/opt/china2go-ai/backend/data/app.db'),
'messages':dict(d.execute('select count(*) count,min(created_at) earliest,max(created_at) latest,max(id) max_id from message_events').fetchone()),
'conversations':d.execute('select count(*) from conversation_states').fetchone()[0],
'schemas':{t:[r['name'] for r in d.execute('pragma table_info('+t+')')] for t in ['message_events','conversation_states','handoff_tasks']}}))""")
    p=OUT/'source-inventory.json'
    if p.exists():raise ValueError('Preserve existing capture boundary')
    p.write_bytes(raw);print(raw.decode())

def capture():
    inv=json.loads((OUT/'source-inventory.json').read_text('utf8'));boundary=int(inv['messages']['max_id'])
    parts=OUT/'source-parts';parts.mkdir(exist_ok=True)
    for low in range(0,boundary,2500):
        high=min(low+2500,boundary);p=parts/f'{low:09d}-{high:09d}.json'
        if p.exists():continue
        code=f"""
rows=[dict(r) for r in d.execute('select id,conversation_state_id,chatwoot_message_id,direction,private,content_type,content,status,created_at,attribution,attachments from message_events where id>? and id<=? order by id',({low},{high}))]
for r in rows:
 a=r.pop('attachments')
 try:a=json.loads(a) if isinstance(a,str) else a
 except (ValueError,TypeError):a=[]
 r['attachment_count']=len(a or [])
 r['attachment_types']=[x.get('file_type') or x.get('type') for x in (a or []) if isinstance(x,dict)]
sys.stdout.buffer.write(zlib.compress(json.dumps(rows,ensure_ascii=False).encode()))
"""
        raw=zlib.decompress(query(code));json.loads(raw);p.write_bytes(raw)
        print(json.dumps({'page_end':high,'boundary':boundary}),flush=True)
    cpath=OUT/'conversations-private.json'
    if not cpath.exists():
        cpath.write_bytes(query("print(json.dumps([dict(r) for r in d.execute('select id,chatwoot_conversation_id from conversation_states order by id')]))"))
    handoffs=OUT/'handoffs-private.json'
    if not handoffs.exists():
        handoffs.write_bytes(query("print(json.dumps([dict(r) for r in d.execute('select id,conversation_state_id,reason_code,status,created_at,completed_at from handoff_tasks order by id')]))"))
    messages=[]
    for p in sorted(parts.glob('*.json')):messages.extend(json.loads(p.read_text('utf8')))
    assert len({m['id'] for m in messages})==len(messages)
    data={'conversations':json.loads(cpath.read_text('utf8')),'messages':messages,'source':'production_local_event_store',
          'capture_boundary_id':boundary,'snapshot_consistent':False,
          'capture_note':'Bounded paginated read, not a single transaction snapshot. Message edits/statuses may change during capture. Attachments omitted; local event store is not proven complete Chatwoot history.'}
    target=OUT/'source-private.json';target.write_text(json.dumps(data,ensure_ascii=False),'utf8')
    summary={'conversations':len(data['conversations']),'messages':len(messages),'expected_at_inventory':inv['messages']['count'],
             'count_matches':len(messages)==inv['messages']['count'],'sha256':hashlib.sha256(target.read_bytes()).hexdigest(),
             'source':data['source'],'platform_completeness':'not_verified','attachment_content_available':False,'paid_calls':0}
    (OUT/'capture-summary.json').write_text(json.dumps(summary,indent=2),'utf8');print(json.dumps(summary))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['inventory','capture']);a=p.parse_args()
    inventory() if a.action=='inventory' else capture()

