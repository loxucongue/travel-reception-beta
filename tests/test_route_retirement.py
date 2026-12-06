import gzip
import json
import pytest
from sqlalchemy import select
from beta.db import factory, initialize, put, Record, Job
from scripts.retire_legacy_route_data import retire, KINDS

@pytest.fixture
def state(tmp_path):
    engine, sessions=factory('sqlite:///'+str(tmp_path/'beta.db'))
    initialize(engine)
    with sessions() as db:
        for kind in KINDS|{'user','cost','budget','message','tool'}:
            put(db,kind,{'sentinel':kind},id=kind)
        db.add(Job(id='pending',kind='reception',dedup_key='pending',status='queued',owner='user'))
        db.commit()
    return engine,sessions,tmp_path

def test_backup_retirement_preserves_ledger_and_evidence(state):
    e,s,p=state
    before=retire(e,s,p)
    result=retire(e,s,p,before['selected_digest'],True)
    assert not any(result['active_counts'].values())
    assert result['preserved_digest']==before['preserved_digest']
    backup=json.loads(gzip.decompress(__import__('pathlib').Path(result['backup']).read_bytes()))
    assert any(r['kind']=='release' for r in backup['records'])
    with s() as db:
        assert db.get(Record,'release').kind=='retired_release'
        assert db.get(Record,'message').payload=={'sentinel':'message'}
        assert db.get(Record,'tool').kind=='tool'
        assert db.get(Job,'pending').status=='cancelled'
    again=retire(e,s,p)
    assert retire(e,s,p,again['selected_digest'],True)['status']=='already_empty'

def test_changed_catalogue_aborts_without_mutation(state):
    e,s,p=state
    with pytest.raises(ValueError,match='Data changed'):
        retire(e,s,p,'wrong-digest',True)
    with s() as db: assert db.get(Record,'route').kind=='route'
    assert not list(p.glob('*.gz'))

def test_inflight_aborts_without_mutation(state):
    e,s,p=state
    with s() as db:
        db.get(Job,'pending').status='running';db.commit()
    before=retire(e,s,p)
    with pytest.raises(ValueError,match='In-flight'):
        retire(e,s,p,before['selected_digest'],True)
    with s() as db: assert db.get(Record,'route').kind=='route'

def test_dry_run_does_not_retire(state):
    e,s,p=state
    assert retire(e,s,p)['selected_counts']['route']==1
    with s() as db: assert db.get(Record,'route').kind=='route'
    assert not list(p.glob('*.gz'))

def test_native_backup_preserves_costs_and_is_restorable(state,monkeypatch):
    import sqlite3
    from scripts import retire_local_business_data as native
    e,s,p=state
    monkeypatch.setattr(native,'ROOT',p)
    monkeypatch.setattr(native,'DATABASES',['beta.db'])
    result=native.retire_local('beta.db')
    assert result['sqlite_integrity_check']=='ok'
    with sqlite3.connect(p/result['backup']) as backup:
        assert backup.execute("select kind from records where id='route'").fetchone()[0]=='route'
        assert backup.execute("select status from jobs where id='pending'").fetchone()[0]=='queued'
    with s() as db:
        assert db.get(Record,'cost').payload=={'sentinel':'cost'}
        assert db.get(Record,'route').kind=='retired_route'
        assert db.get(Job,'pending').status=='cancelled'
    assert native.retire_local('beta.db')['status']=='already_empty'
