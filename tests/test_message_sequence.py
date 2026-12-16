"""A clock tick (or a small backward correction) must not invert the guest and reply."""
from datetime import datetime, timezone, timedelta
from sqlalchemy import select

from beta import db as store


def test_serialized_messages_keep_writer_order_across_transactions(monkeypatch, tmp_path):
    engine, sessions = store.factory('sqlite:///' + (tmp_path / 'clock.sqlite').as_posix())
    store.Base.metadata.create_all(engine)
    fixed = datetime(2026, 12, 16, tzinfo=timezone.utc)

    class Clock(datetime):
        point = fixed

        @classmethod
        def now(cls, tz):
            return cls.point.astimezone(tz)

    monkeypatch.setattr(store, 'datetime', Clock)
    with sessions.begin() as db:
        store.put(db, 'message', {'role': 'user', 'occurred_at': 'original'}, owner='chat', id='z')
        store.put(db, 'message', {'role': 'assistant'}, owner='chat', id='y')
    with sessions.begin() as db:
        Clock.point -= timedelta(milliseconds=1)
        store.put(db, 'message', {'role': 'user'}, owner='chat', id='x')
        unrelated = store.put(db, 'message', {'role': 'user'}, owner='other', id='w')
        assert unrelated.created_at == Clock.point
        Clock.point += timedelta(seconds=1)
        normal = store.put(db, 'message', {'role': 'assistant'}, owner='chat', id='a')
        assert normal.created_at == Clock.point
    with sessions() as db:
        messages = list(db.scalars(select(store.Record).where(store.Record.owner == 'chat')
                                   .order_by(store.Record.created_at, store.Record.id)))
        assert [item.id for item in messages] == ['z', 'y', 'x', 'a']
        assert messages[0].payload['occurred_at'] == 'original'
        assert all(a.created_at < b.created_at for a, b in zip(messages, messages[1:]))
