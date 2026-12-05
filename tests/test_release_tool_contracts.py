import asyncio
from copy import deepcopy

import pytest

from beta.catalog import Catalog
from beta.catalog_actions import CONTRACTS
from beta.catalog_release import compile_catalog_release, default_configuration, release_tool_contracts
from beta.catalog_runtime import reception
from beta.db import Job, put
from beta.domain import TripNeeds
from test_boundaries import env, client


def compile_trial():
    return compile_catalog_release(default_configuration('catalog'), Catalog().model_dump(mode='json'), trial=True)


def test_contract_change_changes_release_digest_and_keeps_original_frozen(monkeypatch):
    old = compile_trial()
    frozen = deepcopy(old['tool_contracts'])
    model, description = CONTRACTS['search_catalog']
    monkeypatch.setitem(CONTRACTS, 'search_catalog', (model, description + ' Updated contract.'))
    new = compile_trial()
    assert old['tool_contracts'] == frozen
    assert old['digest'] != new['digest']
    with pytest.raises(ValueError, match='compile and evaluate'):
        release_tool_contracts(old)
    assert release_tool_contracts(new) == new['tool_contracts']


def test_contract_copy_and_disabled_tool_scope():
    cfg = default_configuration('catalog')
    cfg['tools'].remove('compare_options')
    release = compile_catalog_release(cfg, {}, trial=True)
    result = release_tool_contracts(release)
    assert 'compare_options' not in {t['function']['name'] for t in result}
    result[0]['function']['description'] = 'adapter mutation'
    assert release_tool_contracts(release) != result


@pytest.mark.parametrize('missing', [False, True])
def test_stale_contract_stops_before_model_or_state_writes(env, monkeypatch, missing):
    snapshot = compile_trial()
    if missing:
        del snapshot['tool_contracts']
    else:
        model, description = CONTRACTS['search_catalog']
        monkeypatch.setitem(CONTRACTS, 'search_catalog', (model, description + ' changed'))
    with env[1]() as db:
        put(db, 'release', snapshot, id='contract-release')
        put(db, 'trip', TripNeeds(customer_id='c').model_dump(mode='json'), id='contract-trip')
        session = put(db, 'session', {'release_id':'contract-release', 'trip_id':'contract-trip', 'mode':'sales'}, id='contract-session')
        db.add(Job(id='contract-job', kind='reply', owner=session.id, status='running',
                   payload={'revision':session.revision}, dedup_key='contract-job'))
        db.commit()
    def no_model(_):
        pytest.fail('Stale contract must not invoke a model')
    with pytest.raises(ValueError, match='Tool contracts'):
        asyncio.run(reception(env[1], 'contract-job', no_model))


def test_stale_release_rejected_at_entrypoints_without_jobs_or_deployment(env):
    from sqlalchemy import select, func
    from beta.db import Record
    c = client(env)
    stale = compile_trial()
    del stale['tool_contracts']
    with env[1]() as db:
        put(db, 'release', stale, id='stale')
        db.commit()
        before = db.scalar(select(func.count()).select_from(Record))
    for path, body in [('/api/releases/stale/publish', {}),
                       ('/api/releases/stale/evaluate', {}),
                       ('/api/sessions', {'release_id':'stale','mode':'sales'})]:
        response = c.post(path, json=body)
        assert response.status_code == 409
        assert 'compile and evaluate' in response.json()['detail']
    with env[1]() as db:
        assert db.scalar(select(func.count()).select_from(Record)) == before
        assert db.scalar(select(func.count()).select_from(Job)) == 0


def test_historical_unapproved_model_cannot_create_new_work(env):
    from sqlalchemy import select,func
    from beta.db import Record
    from beta.config import digest
    c=client(env)
    old=compile_trial()
    old['model_spec']={'profile':'pro','model':'deepseek-v4-pro'}
    old['digest']=digest({k:v for k,v in old.items() if k!='digest'})
    with env[1]() as db:
        put(db,'release',old,id='historical-pro');db.commit()
    for path,body in [('/api/releases/historical-pro/evaluate',{}),
                      ('/api/sessions',{'release_id':'historical-pro','mode':'sales'})]:
        response=c.post(path,json=body)
        assert response.status_code==409 and 'Flash' in response.json()['detail']
    with env[1]() as db:
        assert db.get(Record,'historical-pro').payload==old
        assert db.scalar(select(func.count()).select_from(Job))==0


def test_compile_reports_unapproved_profile_as_configuration_error(env,monkeypatch):
    import json
    from beta.db import Record
    c=client(env)
    draft=c.post('/api/drafts').json()
    with env[1]() as db:
        record=db.get(Record,draft['id']);record.payload={**record.payload,'provider':'wrong'};db.commit()
    monkeypatch.setenv('MODEL_PROFILES',json.dumps({'wrong':{'model':'deepseek-v4-pro'}}))
    response=c.post('/api/drafts/'+draft['id']+'/compile')
    assert response.status_code==422 and 'Flash' in response.json()['detail']
