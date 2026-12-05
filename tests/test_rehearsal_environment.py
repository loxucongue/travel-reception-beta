import json
import os
import sqlite3
import pytest
from scripts import rehearsal_environment as module


@pytest.fixture
def isolated(tmp_path,monkeypatch):
    monkeypatch.setattr(module,'ROOT',tmp_path)
    monkeypatch.setattr(module,'CREDENTIAL_SOURCE',tmp_path/'model.env')
    monkeypatch.setenv('PAID_MODELS_ENABLED','false')
    for key in ('DATABASE_URL','MODEL_PROFILES','BETA_TEST_MODEL_KEY'):
        monkeypatch.setenv(key,'test-before')
    (tmp_path/'private').mkdir()
    return tmp_path


def ledger(root,payload):
    path=root/'private/real-acceptance.db'
    with sqlite3.connect(path) as db:
        db.execute('create table records(id text,kind text,payload text)')
        if payload is not None:
            db.execute('insert into records values(?,?,?)',('model-budget','budget',json.dumps(payload)))
    return path


def test_missing_ledger_never_creates_or_enables_paid_calls(isolated):
    with pytest.raises(sqlite3.OperationalError):module.environment()
    assert not (isolated/'private/real-acceptance.db').exists()
    assert os.environ['PAID_MODELS_ENABLED']=='false'


@pytest.mark.parametrize('payload',[None,{'approved':False}, {'approved':True},
    {'approved':True,'authorizations':[{'id':'existing'}],'reserved_cny':30,'limit_cny':30}])
def test_unapproved_or_exhausted_ledger_never_loads_credentials(isolated,payload):
    path=ledger(isolated,payload);original=path.read_bytes()
    with pytest.raises(ValueError):module.environment()
    assert path.read_bytes()==original
    assert os.environ['PAID_MODELS_ENABLED']=='false'


def test_environment_preserves_cumulative_cost_and_only_imports_model_credentials(isolated):
    path=ledger(isolated,{'approved':True,'authorizations':[{'id':'existing'}],
        'reserved_cny':12.34,'limit_cny':30})
    original=path.read_bytes()
    module.CREDENTIAL_SOURCE.write_text('DEEPSEEK_API_KEY=test-only\nDEEPSEEK_BASE_URL=https://example.invalid\nCHATWOOT_TOKEN=must-not-import\n',encoding='utf8')
    sessions=module.environment()
    assert sessions and path.read_bytes()==original
    assert os.environ['BETA_TEST_MODEL_KEY']=='test-only'
    assert 'CHATWOOT_TOKEN' not in os.environ
    assert 'must-not-import' not in os.environ['MODEL_PROFILES']
    profiles=json.loads(os.environ['MODEL_PROFILES'])
    assert set(profiles)=={'flash'}
    assert profiles['flash']['model']=='deepseek-flash'
