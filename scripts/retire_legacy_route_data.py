"""User-authorized Beta catalogue retirement. Dry-run by default.

Retain immutable source payloads as non-operational record kinds and a verified
offline snapshot. Never clears accounts, cost ledger, original files or code.
"""
import argparse
from collections import Counter
from datetime import datetime
import gzip
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from sqlalchemy import select, text, func, create_engine, DateTime
from sqlalchemy.orm import Session
from beta.db import factory, Record, Job, put, Base

KINDS={'catalog','route','offer','knowledge','material','import_receipt','import_manifest',
       'draft','release','deployment','candidate','scenario','session','trip','customer','annotation'}
PRESERVE={'user','login','budget','budget_allocation','cost'}
PENDING={'queued','scheduled','waiting_response','evaluation_pending','paused','blocked'}

def encode(value):
    return json.dumps(value,ensure_ascii=False,sort_keys=True,default=lambda x:x.isoformat()).encode('utf8')

def rows(db, model):
    return [{c.name:getattr(r,c.name) for c in model.__table__.columns}
            for r in db.scalars(select(model).order_by(model.id))]

def fingerprint(records):
    return hashlib.sha256(encode([r for r in records if r['kind'] in PRESERVE])).hexdigest()

def retire(engine,sessions,backup_dir,expected_digest=None,apply=False):
    with sessions() as db:
        if apply and engine.dialect.name=='postgresql':
            db.execute(text("SET LOCAL lock_timeout='5s'"))
            db.execute(text('LOCK TABLE records, jobs IN EXCLUSIVE MODE'))
        elif apply and engine.dialect.name=='sqlite':
            db.execute(text('BEGIN IMMEDIATE'))
        records=rows(db,Record);jobs=rows(db,Job)
        selected=[r for r in records if r['kind'] in KINDS]
        digest=hashlib.sha256(encode(selected)).hexdigest()
        result={'selected_digest':digest,'selected_counts':dict(Counter(r['kind'] for r in selected)),
                'preserved_digest':fingerprint(records),'running_jobs':[j['id'] for j in jobs if j['status']=='running']}
        if not apply:return result
        if result['running_jobs']:raise ValueError('In-flight work must finish before retirement')
        if expected_digest!=digest:raise ValueError('Data changed after inspection; no mutation')
        if not selected:return {**result,'status':'already_empty'}
        backup_dir=Path(backup_dir).resolve();backup_dir.mkdir(parents=True,exist_ok=True)
        path=backup_dir/('route-retirement-'+datetime.now().strftime('%Y%m%dT%H%M%S%f')+'.json.gz')
        original=encode({'records':records,'jobs':jobs,'selected_kinds':sorted(KINDS)})
        with path.open('xb') as stream:stream.write(gzip.compress(original))
        os.chmod(path,0o600)
        if gzip.decompress(path.read_bytes())!=original:raise ValueError('Backup verification failed')
        # Verify a restore round-trip independent of the live database.
        restored=json.loads(gzip.decompress(path.read_bytes()))
        check_engine=create_engine('sqlite:///:memory:')
        Base.metadata.create_all(check_engine)
        with Session(check_engine) as check:
            for name,model in [('records',Record),('jobs',Job)]:
                for row in restored[name]:
                    values=dict(row)
                    for column in model.__table__.columns:
                        if isinstance(column.type,DateTime) and values.get(column.name):
                            values[column.name]=datetime.fromisoformat(values[column.name])
                    check.add(model(**values))
                check.flush()
                copies=rows(check,model)
                assert len(copies)==len(restored[name])
                for original_row,copy in zip(restored[name],copies):
                    for column in model.__table__.columns:
                        if not isinstance(column.type,DateTime):
                            assert original_row[column.name]==copy[column.name]
        check_engine.dispose()
        affected_sessions={r['id'] for r in selected if r['kind']=='session'}
        changed_jobs=[]
        for j in db.scalars(select(Job)):
            if j.status in PENDING:
                j.status='cancelled';j.error='User retired legacy route data; awaiting new business import'
                changed_jobs.append(j.id)
        for r in db.scalars(select(Record).where(Record.kind.in_(KINDS))):
            r.kind='retired_'+r.kind
            r.revision+=1
        db.flush()
        if fingerprint(rows(db,Record))!=result['preserved_digest']:raise ValueError('Protected record changed')
        result.update(status='retired',backup=str(path),backup_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                      restore_roundtrip_verified=True,cancelled_jobs=changed_jobs,retired_sessions=len(affected_sessions))
        put(db,'audit',{'action':'retire_legacy_route_data','authorization':'User request 2026-12-06: clear 1.0-imported line knowledge before new business import',**result},owner='operator')
        db.commit()
        result['active_counts']={k:db.scalar(select(func.count()).select_from(Record).where(Record.kind==k)) for k in KINDS}
        assert not any(result['active_counts'].values())
        return result

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--apply',action='store_true');p.add_argument('--expected-digest');p.add_argument('--backup-dir',required=True);args=p.parse_args()
    if not os.environ.get('DATABASE_URL'):raise ValueError('Explicit Beta database is required')
    engine,sessions=factory()
    print(json.dumps(retire(engine,sessions,args.backup_dir,args.expected_digest,args.apply),ensure_ascii=False))
