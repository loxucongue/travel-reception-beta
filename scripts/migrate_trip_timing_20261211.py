"""One-time Beta trip-schema migration, never a runtime compatibility branch.

Default is read-only. Apply only to an isolated/drained Beta database under the
release lock. Row snapshots complement (do not replace) the deployment database
backup. Historical model/evaluation evidence is deliberately not rewritten.
"""
import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
from datetime import datetime, timezone

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from sqlalchemy import select, text
from beta.db import Job, Record, factory
from beta.domain import Claim, TripNeeds

LEGACY_TOPIC = 'previous_date_statement'


def converted_trip(payload):
    if payload.get('schema_version', 1) == 2:
        TripNeeds.model_validate(payload)
        return deepcopy(payload)
    if payload.get('schema_version', 1) != 1:
        raise ValueError('Unsupported trip schema; no guess or overwrite')
    result = deepcopy(payload)
    old = result.get('dates', {})
    # Validate its shape but preserve the exact stored value/source, including
    # old unclassified text. Migration cannot reinterpret customer language.
    if old:
        validated = Claim.model_validate(old).model_dump(mode='json')
        meaningful = validated != Claim().model_dump(mode='json')
    else:
        meaningful = False
    result['schema_version'] = 2
    result['dates'] = {LEGACY_TOPIC: old} if meaningful else {}
    TripNeeds.model_validate(result)
    return result


def encoded(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'))


def record_state(row):
    return {'id':row.id, 'kind':row.kind, 'owner':row.owner, 'revision':row.revision,
            'payload':deepcopy(row.payload)}


def migration_plan(db):
    changes = []
    migrated = set()
    for row in db.scalars(select(Record).where(Record.kind == 'trip')):
        after = converted_trip(row.payload)
        if after == row.payload: continue
        migrated.add(row.id)
        changes.append({'before':record_state(row), 'after_payload':after})
    for row in db.scalars(select(Record).where(Record.kind.in_(['session', 'travel_plan']))):
        if row.payload.get('trip_id') not in migrated: continue
        after = deepcopy(row.payload)
        if row.kind == 'travel_plan':
            constraints = after.get('constraints', {})
            if 'dates' not in constraints: continue
            key = 'dates:' + LEGACY_TOPIC
            if key in constraints: raise ValueError('Conflicting old and new date bindings')
            constraints[key] = constraints.pop('dates')
            after['version'] += 1
        # Session revision invalidates old calculations/generation, without
        # creating messages or tasks. Deployment must already be drained.
        changes.append({'before':record_state(row), 'after_payload':after})
    return changes


def apply_migration(db, backup_path):
    if db.scalar(select(Job.id).where(Job.status.in_([
            'running','queued','scheduled','waiting_response','evaluation_pending','pending'])).limit(1)):
        raise ValueError('Drain/isolate active Beta jobs before migration')
    plan = migration_plan(db)
    backup_path = Path(backup_path)
    backup_path.parent.mkdir(parents=True, exist_ok=True)
    payload = {'schema':'trip-timing-migration-v2','created_at':datetime.now(timezone.utc).isoformat(),
        'changes':plan,'scope':'Trip, current plan bindings and session revisions only. Raw history, catalogue, users and cost ledger unchanged.'}
    raw = encoded(payload).encode('utf-8')
    # Exclusive creation: never overwrite a prior rollback snapshot.
    with backup_path.open('xb') as f: f.write(raw)
    if backup_path.read_bytes() != raw: raise ValueError('Backup verification failed')
    for change in plan:
        before = change['before']
        row = db.get(Record, before['id'], with_for_update=True)
        if record_state(row) != before: raise ValueError('Concurrent change; rollback transaction')
        row.payload = change['after_payload']; row.revision += 1
    return {'changed_records':len(plan), 'backup_sha256':hashlib.sha256(raw).hexdigest()}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database-env', required=True, help='Environment variable holding the verified isolated Beta database URL')
    parser.add_argument('--expected-database', required=True, help='Exact database name/path from the environment fingerprint')
    parser.add_argument('--apply', action='store_true'); parser.add_argument('--backup')
    args = parser.parse_args()
    engine, sessions = factory(os.environ[args.database_env])
    if engine.url.database != args.expected_database:
        raise ValueError('Database fingerprint differs')
    with sessions() as db:
        if args.apply:
            if not args.backup: parser.error('--backup required for apply')
            if engine.dialect.name == 'sqlite': db.execute(text('BEGIN IMMEDIATE'))
            elif engine.dialect.name == 'postgresql':
                db.execute(text("SELECT pg_advisory_xact_lock(hashtext('travel-reception-trip-timing-v2'))"))
            else: raise ValueError('Unsupported migration database')
            result = apply_migration(db, args.backup); db.commit()
        else:
            plan = migration_plan(db)
            result = {'read_only':True, 'changed_records':len(plan),
                      'by_kind':{kind:sum(c['before']['kind']==kind for c in plan) for kind in ('trip','session','travel_plan')}}
        print(json.dumps(result, ensure_ascii=False))
