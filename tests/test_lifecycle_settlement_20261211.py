import json
import pytest
from beta.db import Base, Job, Record, factory, put
from scripts.settle_lifecycle_20261211 import settle


def ledgers(tmp_path):
    batch = tmp_path / 'calibration'; batch.mkdir()
    master_path = tmp_path / 'master.db'
    makers = []
    for path, amount in [(master_path, 150), (batch / 'replays.db', 7.5)]:
        engine, maker = factory('sqlite:///' + path.as_posix())
        Base.metadata.create_all(engine)
        with maker() as db:
            put(db, 'budget', {'reserved_cny': amount, 'approved': True}, id='model-budget')
            db.commit()
        makers.append(maker)
    with makers[0]() as db:
        put(db, 'cost', {'status': 'reserved'}, id='allocation'); db.commit()
    with makers[1]() as db:
        put(db, 'cost', {'status': 'settled', 'charged_cny': 7})
        put(db, 'cost', {'status': 'completed_reserved', 'reserved_cny': .5})
        db.commit()
    (batch / 'allocation.json').write_text(json.dumps({
        'master_reservation_id': 'allocation', 'amount_cny': 50,
        'authorization': 'lifecycle-budget-20261211.json'}), 'utf8')
    return batch, master_path, makers


def test_settlement_retry_preserves_other_spend_and_unknown_usage(tmp_path):
    batch, master_path, makers = ledgers(tmp_path)
    first = settle(batch, master_path)
    assert settle(batch, master_path) == first
    assert first['cost_and_reservations_cny'] == 7.5
    assert first['known_cost_cny'] == 7
    assert first['unresolved_request_count'] == 1
    with makers[0]() as db:
        assert db.get(Record, 'model-budget').payload['reserved_cny'] == 107.5
    with makers[1]() as db:
        assert db.get(Record, 'model-budget').payload['approved'] is False


def test_settlement_refuses_running_job(tmp_path):
    batch, master_path, makers = ledgers(tmp_path)
    with makers[1]() as db:
        db.add(Job(kind='evaluation_turn', status='running', dedup_key='active', owner='s'))
        db.commit()
    with pytest.raises(ValueError, match='Running jobs'):
        settle(batch, master_path)
    with makers[0]() as db:
        assert db.get(Record, 'model-budget').payload['reserved_cny'] == 150
    with makers[1]() as db:
        assert db.get(Record, 'model-budget').payload['approved'] is True
