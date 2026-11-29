import asyncio
import threading
from contextlib import aclosing

import pytest

from beta.catalog_runtime import prefetch_completed_reads


def event(name, arguments='{}'):
    return {'type': 'tool', 'id': name, 'name': name, 'arguments': arguments}


def test_completed_read_starts_before_stream_ends_and_is_reused(monkeypatch):
    started = threading.Event()
    calls = []
    def read(snapshot, name, arguments, **kw):
        calls.append(name); started.set()
        return {'status': 'success', 'name': name}
    monkeypatch.setattr('beta.catalog_runtime.read_call', read)
    async def run():
        async def stream():
            yield event('search_catalog')
            assert await asyncio.to_thread(started.wait, 1)
            yield {'type': 'text', 'text': 'still generating'}
        prepared = {}
        result = [x async for x in prefetch_completed_reads(stream(),
            {'config': {'tools': ['search_catalog']}}, 'platform', prepared)]
        assert len(result) == 2
        assert prepared[0]['status'] == 'success'
    asyncio.run(run())
    assert calls == ['search_catalog']


def test_write_barrier_disabled_calls_and_invalid_json_never_prefetch(monkeypatch):
    calls = []
    monkeypatch.setattr('beta.catalog_runtime.read_call', lambda *a, **kw: calls.append(a[1]))
    async def run():
        async def stream():
            yield event('read_catalog')  # disabled
            yield event('search_catalog', '{')  # incomplete
            yield event('update_trip')  # write barrier
            yield event('search_catalog')
        prepared = {}
        async for _ in prefetch_completed_reads(stream(),
                {'config': {'tools': ['search_catalog', 'update_trip']}}, 'platform', prepared):
            pass
        assert prepared == {}
    asyncio.run(run())
    assert not calls


def test_consumer_cancellation_closes_provider_without_committing(monkeypatch):
    closed = []
    monkeypatch.setattr('beta.catalog_runtime.read_call', lambda *a, **kw: {'status':'success'})
    async def run():
        async def provider():
            try:
                yield event('search_catalog')
                await asyncio.sleep(60)
            finally:
                closed.append(True)
        prepared = {}
        with pytest.raises(asyncio.CancelledError):
            async with aclosing(prefetch_completed_reads(provider(),
                    {'config': {'tools': ['search_catalog']}}, 'platform', prepared)) as source:
                async for _ in source:
                    raise asyncio.CancelledError()
        assert prepared == {}
        assert closed == [True]
    asyncio.run(run())


def test_stream_failure_discards_read_result(monkeypatch):
    monkeypatch.setattr('beta.catalog_runtime.read_call', lambda *a, **kw: {'status':'success'})
    async def run():
        async def stream():
            yield event('search_catalog')
            await asyncio.sleep(0.01)
            raise RuntimeError('provider disconnected')
        prepared = {}
        with pytest.raises(RuntimeError, match='disconnected'):
            async with aclosing(prefetch_completed_reads(stream(),
                    {'config': {'tools': ['search_catalog']}}, 'platform', prepared)) as source:
                async for _ in source:
                    pass
        assert prepared == {}
    asyncio.run(run())
