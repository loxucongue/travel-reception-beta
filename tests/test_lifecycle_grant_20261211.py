import json
import sqlite3
import pytest
from scripts import authorize_lifecycle_20261211 as grant


def ledger(tmp_path, monkeypatch):
    monkeypatch.setattr(grant, 'ROOT', tmp_path)
    (tmp_path/'private').mkdir()
    path=tmp_path/'private/real-acceptance.db'
    payload={'approved':True,'reserved_cny':83.25,'limit_cny':100,
             'authorizations':[{'id':'older-grant','additional_cny':100}]}
    with sqlite3.connect(path) as db:
        db.execute('create table records(id text,kind text,payload text)')
        db.execute('insert into records values(?,?,?)',('model-budget','budget',json.dumps(payload)))
    return path


def test_retry_registers_once_and_keeps_prior_spend(tmp_path, monkeypatch):
    path=ledger(tmp_path,monkeypatch)
    grant.main();grant.main()
    with sqlite3.connect(path) as db:
        b=json.loads(db.execute('select payload from records').fetchone()[0])
    assert b['reserved_cny']==83.25
    assert b['limit_cny']==300
    assert len(b['authorizations'])==2
    receipt=json.loads((tmp_path/'private/lifecycle-budget-20261211.json').read_text('utf8'))
    assert receipt['task_stop_at_reserved_cny']==283.25


def test_conflicting_receipt_rolls_back_grant(tmp_path, monkeypatch):
    path=ledger(tmp_path,monkeypatch)
    (tmp_path/'private/lifecycle-budget-20261211.json').write_text('{}','utf8')
    with pytest.raises(ValueError,match='Receipt mismatch'):grant.main()
    with sqlite3.connect(path) as db:
        b=json.loads(db.execute('select payload from records').fetchone()[0])
    assert b['limit_cny']==100
    assert len(b['authorizations'])==1
