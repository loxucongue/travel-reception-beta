"""Read-only source-system business overlays; never copies auth/channel settings."""
import hashlib
import json
from pathlib import Path
from scripts.source_business_inventory import connect_source


def main():
    expected=json.loads(Path('private/business-inventory.json').read_text(encoding='utf8'))['hostname']
    source='''
import sqlite3,json,socket
from datetime import datetime,timezone
assert socket.gethostname()==EXPECTED_HOST
db=sqlite3.connect('file:/opt/china2go-ai/backend/data/app.db?mode=ro',uri=True)
db.row_factory=sqlite3.Row
config=db.execute("select value from app_settings where key='route_reception_config'").fetchone()
published=[dict(r) for r in db.execute("""select s.id as source_id,s.name,s.status,s.ai_enabled,s.runtime_scope,
 r.id as revision_id,r.title,r.content,r.content_hash,r.published_at
 from web_knowledge_sources s join web_knowledge_revisions r on r.id=s.published_revision_id
 order by s.id limit 201""")]
print(json.dumps({'hostname':socket.gethostname(),'collected_at':datetime.now(timezone.utc).isoformat(),
 'route_reception_config':json.loads(config[0]) if config else None,
 'published_sources':published[:200],'truncated':len(published)>200},ensure_ascii=False))
'''.replace('EXPECTED_HOST',repr(expected))
    with connect_source() as client:
        stdin,out,err=client.exec_command('python3 -',timeout=60)
        stdin.write(source);stdin.channel.shutdown_write()
        raw=out.read();error=err.read()
        if out.channel.recv_exit_status():raise RuntimeError(error.decode()[:300])
    data=json.loads(raw)
    if data['truncated']:raise ValueError('Source inventory exceeds bound; inspect scope before continuing')
    Path('private/business-overlays.json').write_bytes(raw)
    report={'source_hostname':expected,'collected_at':data['collected_at'],
            'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),
            'config_sections':list(data['route_reception_config'] or {}),
            'published_sources':[{'source_id':r['source_id'],'name':r['name'],'revision_id':r['revision_id'],
                'runtime_scope':r['runtime_scope'],'status':r['status'],'ai_enabled':r['ai_enabled'],
                'content_hash':r['content_hash'],'characters':len(r['content'] or '')} for r in data['published_sources']],
            'imported_into_beta':False,'business_review':'pending'}
    Path('docs/tibet-stage1/business-overlay-inventory.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf8')
    print(json.dumps(report,ensure_ascii=False))


if __name__=='__main__':main()
