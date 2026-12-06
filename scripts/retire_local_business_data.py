"""Bounded-memory retirement for large local evaluation SQLite databases.

Retains native SQLite backups and historical events. Never targets arbitrary
paths or the production project. No model calls, network calls or source deletion.
"""
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import sqlite3
import sys
from uuid import uuid4

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from scripts.retire_legacy_route_data import KINDS, PENDING, PRESERVE
DATABASES=['data/beta.db','private/real-acceptance.db','private/tibet-ui-preview.db',
           'private/current-ui-acceptance.db','private/catalog-ui.db']

def digest(db,kinds):
    h=hashlib.sha256()
    for row in db.execute('select * from records where kind in ('+','.join('?' for _ in kinds)+') order by id',sorted(kinds)):
        h.update(json.dumps(tuple(row),ensure_ascii=False,sort_keys=True).encode('utf8'))
    return h.hexdigest()

def retire_local(relative):
    assert relative in DATABASES
    path=(ROOT/relative).resolve();assert path.is_relative_to(ROOT) and path.is_file()
    directory=ROOT/'private/business-intake-20261206/backups';directory.mkdir(parents=True,exist_ok=True)
    with sqlite3.connect(path,timeout=5) as db:
        db.execute('BEGIN IMMEDIATE')
        if db.execute("select count(*) from jobs where status='running'").fetchone()[0]:raise ValueError('In-flight jobs')
        counts=dict(db.execute('select kind,count(*) from records group by kind'))
        selected={k:v for k,v in counts.items() if k in KINDS}
        protected=digest(db,PRESERVE)
        if not selected:return {'database':relative,'status':'already_empty','preserved_digest':protected}
        backup=directory/(path.stem+'-'+datetime.now().strftime('%Y%m%dT%H%M%S')+'.db')
        # Read through a second connection while BEGIN IMMEDIATE excludes writers.
        with sqlite3.connect('file:'+path.as_posix()+'?mode=ro',uri=True) as reader,sqlite3.connect(backup) as copy:
            reader.backup(copy,pages=1024)
            assert copy.execute('pragma integrity_check').fetchone()[0]=='ok'
            assert dict(copy.execute('select kind,count(*) from records group by kind'))==counts
            assert digest(copy,PRESERVE)==protected
            assert copy.execute('select count(*) from jobs').fetchone()==db.execute('select count(*) from jobs').fetchone()
        placeholders=','.join('?' for _ in KINDS)
        db.execute("update records set kind='retired_'||kind,revision=revision+1 where kind in ("+placeholders+')',sorted(KINDS))
        cancelled=db.execute("update jobs set status='cancelled',error=? where status in ("+','.join('?' for _ in PENDING)+')',
            ['User retired legacy route data; awaiting new business import',*sorted(PENDING)]).rowcount
        assert digest(db,PRESERVE)==protected
        assert db.execute('select count(*) from records where kind in ('+placeholders+')',sorted(KINDS)).fetchone()[0]==0
        h=hashlib.sha256()
        with backup.open('rb') as stream:
            for chunk in iter(lambda:stream.read(1024*1024),b''):h.update(chunk)
        result={'database':relative,'status':'retired','selected_counts':selected,'active_selected_count':0,
                'preserved_digest':protected,'backup':str(backup.relative_to(ROOT)),'backup_sha256':h.hexdigest(),
                'sqlite_integrity_check':'ok','restorable_native_snapshot':True,'cancelled_jobs':cancelled}
        db.execute('insert into records(id,kind,owner,revision,payload,created_at) values(?,?,?,?,?,?)',
            (uuid4().hex,'audit','operator',1,json.dumps({'action':'retire_legacy_route_data',**result}),datetime.now(timezone.utc).isoformat()))
        db.commit()
        return result

if __name__=='__main__':
    output=[]
    for target in DATABASES:
        result=retire_local(target);output.append(result)
        (ROOT/'private/business-intake-20261206/local-retirement.json').write_text(json.dumps(output,ensure_ascii=False,indent=2),encoding='utf8')
        print(json.dumps(result,ensure_ascii=False),flush=True)
