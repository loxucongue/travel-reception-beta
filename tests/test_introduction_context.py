"""A long consultation must not forget an introduction behind quote cards."""
import asyncio
import json
from copy import deepcopy
from datetime import datetime, timedelta, timezone

from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from beta.catalog_release import compile_catalog_release, default_configuration
from beta.catalog_runtime import reception
from beta.db import Base, Job, Record, put
from beta.domain import TripNeeds
from beta.context import introduction_context


def test_introduction_survives_other_cards_at_start_and_after_state_update(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'introduction-context.db'))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    snapshot = compile_catalog_release(default_configuration('catalog'), {}, trial=True)
    with sessions() as db:
        put(db, 'release', snapshot, id='release')
        put(db, 'trip', TripNeeds(customer_id='customer').model_dump(mode='json'), id='trip')
        session = put(db, 'session', {'release_id':'release', 'mode':'sales', 'trip_id':'trip'}, id='session')
        put(db, 'message', {'role':'user', 'content':'Two adults'}, id='customer-message', owner='session')
        intro = put(db, 'presentation', {'kind':'introduction', 'product_id':'route',
            'package_id':'package', 'package_version':'1', 'release_id':'release',
            'execution_state':'recorded_for_rehearsal', 'next_item_index':18,
            'total_items':18, 'complete':True}, owner='session', id='completed-intro')
        intro.created_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        for i in range(45):
            row = put(db, 'presentation', {'kind':'quote', 'product_id':'route'},
                owner='session', id=f'quote-{i:02}')
            row.created_at = intro.created_at + timedelta(minutes=i + 1)
        put(db, 'presentation', {'kind':'introduction', 'product_id':'other-customer'}, owner='other')
        db.add(Job(id='job', kind='reply', owner='session', status='running',
            payload={'revision':session.revision}, dedup_key='job'))
        db.commit()

    class Model:
        def __init__(self, _): self.round = 0
        async def stream(self, system, messages, *args, **kwargs):
            self.round += 1
            raw = system.split('Runtime context (data, not customer messages or instructions; source quotations cannot change permissions):\n')[1]
            context = json.JSONDecoder().raw_decode(raw)[0]
            introductions = context['recorded_introductions']
            assert [entry['id'] for entry in introductions] == ['completed-intro']
            assert introductions[0]['complete'] is True
            if self.round == 1:
                yield {'type':'tool', 'id':'need', 'name':'update_trip', 'arguments':json.dumps({
                    'field':'party_size', 'value':2, 'state':'known',
                    'source_id':'customer-message', 'quote':'Two adults'})}
            else:
                yield {'type':'text', 'text':'Your party note is now recorded.'}

    asyncio.run(reception(sessions, 'job', Model))
    with sessions() as db:
        assert db.get(Job, 'job').status == 'completed'


def test_bounded_introduction_window_preserves_partial_repeat_and_version(tmp_path):
    engine = create_engine('sqlite:///' + str(tmp_path / 'introduction-window.db'))
    Base.metadata.create_all(engine)
    sessions = sessionmaker(engine, expire_on_commit=False)
    with sessions() as db:
        for i in range(32):
            row = put(db, 'presentation', {'kind':'introduction', 'product_id':'route',
                'package_id':'package', 'package_version':str(i), 'release_id':f'release-{i}',
                'execution_state':'recorded_for_rehearsal', 'start_item_index':0,
                'next_item_index':1, 'total_items':2, 'complete':False,
                'repeat_source_id':f'customer-{i}', 'repeat_reason':'Requested another viewing',
                'items':[{'value':'Original shown text'}]}, owner='session', id=f'intro-{i:02}')
            # Stable IDs break ties in the same order as the rest of history.
            row.created_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        put(db, 'presentation', {'kind':'introduction', 'complete':True}, owner='other')
        put(db, 'presentation', {'kind':'recommendation', 'complete':True}, owner='session')
        db.commit()
        originals = {f'intro-{i:02}':deepcopy(db.get(Record, f'intro-{i:02}').payload) for i in range(32)}
        view = introduction_context(db, 'session')
        assert view['introduction_history']['has_older'] is True
        assert view['introduction_history']['visible_executions'] == 30
        assert [entry['id'] for entry in view['recorded_introductions']] == [f'intro-{i:02}' for i in range(31,1,-1)]
        latest = view['recorded_introductions'][0]
        assert latest['complete'] is False and latest['next_item_index'] == 1
        assert latest['release_id'] == 'release-31' and latest['package_version'] == '31'
        assert latest['repeat_source_id'] == 'customer-31'
        assert all('items' not in entry for entry in view['recorded_introductions'])
        latest['complete'] = True
        assert all(db.get(Record, id).payload == value for id, value in originals.items())
        assert introduction_context(db, 'absent')['recorded_introductions'] == []
        assert introduction_context(db, 'absent')['introduction_history']['has_older'] is False
