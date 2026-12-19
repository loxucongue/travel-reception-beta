import asyncio
import ssl
from threading import Event

import pytest
from beta import catalog_runtime, providers
from beta.db import Record
from beta.execution_guard import Superseded
from test_runtime_safety import setup,store


def test_transport_reuses_verified_trust_but_no_client():
    one = providers.model_tls_context()
    assert one.check_hostname and one.verify_mode == ssl.CERT_REQUIRED
    assert providers.model_tls_context() is one


def test_trust_environment_change_does_not_reuse_old_context(monkeypatch):
    monkeypatch.delenv('SSL_CERT_DIR', raising=False)
    providers._trust_context.cache_clear()
    created=[]
    def create():
        token=object()
        created.append(token)
        return token
    monkeypatch.setattr(providers.httpx, 'create_ssl_context', create)
    try:
        before=providers.model_tls_context()
        assert providers.model_tls_context() is before
        monkeypatch.setenv('SSL_CERT_DIR','changed')
        assert providers.model_tls_context() is not before
        assert len(created)==2
    finally:
        providers._trust_context.cache_clear()


def test_arrival_while_preparing_cancels_before_provider_stream(store,monkeypatch):
    sid,jid=setup(store)
    preparing,done=Event(),Event()
    def blocked(*_,**kwargs):
        preparing.set()
        assert done.wait(3)
        return 'private draft', None
    monkeypatch.setattr(catalog_runtime,'model_input',blocked)
    def fail(*_):
        pytest.fail('superseded request should never reach a provider')
    async def run():
        receiving=asyncio.create_task(catalog_runtime.reception(store,jid,fail))
        assert await asyncio.to_thread(preparing.wait,2)
        with store() as db:
            session=db.get(Record,sid)
            session.revision+=1
            db.commit()
        done.set()
        with pytest.raises(Superseded):
            await receiving
    asyncio.run(run())
