import asyncio
import json

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker

from beta.catalog import Catalog
from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from beta.execution_guard import Superseded


@pytest.mark.parametrize('reply', ['', 'I can help check availability; no room has been reserved.'])
def test_handoff_reply_committed_once_with_action(tmp_path, reply):
    engine = create_engine('sqlite:///'+str(tmp_path/'handoff.db'))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    cfg = default_configuration('catalog')
    cfg['provider'] = 'test'
    with sessions() as db:
        put(db, 'release', compile_catalog_release(cfg, Catalog(), trial=True), id='release')
        put(db, 'trip', TripNeeds(customer_id='customer').model_dump(mode='json'), id='trip')
        s = put(db, 'session', {'release_id':'release','mode':'sales','trip_id':'trip'}, id='s')
        put(db, 'message', {'role':'user','content':'Please transfer me'}, owner=s.id,id='guest')
        db.add(Job(id='j', kind='reception', owner=s.id, status='running',
                   payload={'revision':s.revision}, dedup_key='j'))
        db.commit()

    class Model:
        def __init__(self, profile): pass
        async def stream(self, *args):
            yield {'type':'tool','id':'h','name':'handoff',
                   'arguments':json.dumps({'basis':'customer_transfer','source_id':'guest','quote':'Please transfer me','reason':'Explicit transfer', 'customer_message':reply})}

    asyncio.run(reception(sessions, 'j', Model))
    with sessions() as db:
        j = db.get(Job, 'j')
        assert j.status == 'completed' and j.result['action'] == 'handoff'
        assert j.result['sent'] is False
        assert db.get(Record, 's').payload['handoff'] == 'Explicit transfer'
        replies = [r for r in db.scalars(select(Record).where(Record.kind=='message'))
                   if r.payload['role']=='assistant']
        assert len(replies) == bool(reply)
        if reply:
            assert replies[0].id == j.result['message_id']
            assert replies[0].payload['content'] == reply
    with pytest.raises(Superseded):
        asyncio.run(reception(sessions, 'j', Model))


def test_development_assumptions_leave_originals_unchanged():
    from scripts.development_catalog import development_catalog, ROOT
    source = ROOT/'seed/tibet-v2/catalog.json'
    before = source.read_bytes()
    graph, manifest = development_catalog()
    assert source.read_bytes() == before
    assert manifest['trial_only'] and not manifest['business_approved']
    assert manifest['replaced_test_facts']
    assert all(p.audience == 'internal' for p in graph.prices if p.kind == 'settlement')
    for replacement in manifest['replaced_test_facts']:
        e = next(e for e in graph.entities if e.id == replacement['entity_id'])
        f = next(f for f in e.facts if f.id == replacement['fact_id'])
        assert f.evidence[0].source_id == 'development-assumptions-20261129'
        assert f.evidence[0].quote == f.value
    from beta.catalog_service import CatalogService
    item = CatalogService(graph, mode='sales').read(['tibet_essence_8d'], ['included','excluded'])['items'][0]
    assert any(f['key']=='included' and f['value']=='贈送旱地拔蔥影片' for f in item['facts'])
    assert any(f['key']=='excluded' and f['value']=='不包含藏服寫真。' for f in item['facts'])
