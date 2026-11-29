import asyncio
from datetime import datetime
import pytest
from beta.business_clock import business_now, frozen_business_time
from beta.catalog_service import CatalogService
from beta.db import now


def test_clock_requires_timezone_and_restores_after_error():
    with pytest.raises(ValueError):
        with frozen_business_time('2026-11-28T12:00:00'):
            pass
    with pytest.raises(RuntimeError):
        with frozen_business_time('2000-01-01T00:30:00+08:00'):
            assert business_now().year == 2000
            assert now().year != 2000  # audit time is not a business fixture
            assert CatalogService({'entities': []}).today.isoformat() == '2000-01-01'
            raise RuntimeError()
    assert business_now().year != 2000


def test_concurrent_clocks_and_parallel_read_threads_are_isolated():
    async def scenario(value):
        with frozen_business_time(value):
            await asyncio.sleep(0)
            today = await asyncio.to_thread(lambda: CatalogService({'entities': []}).today.isoformat())
            assert business_now().isoformat() == value
            return today
    async def run():
        return await asyncio.gather(scenario('2027-01-01T00:30:00+08:00'), scenario('2028-12-31T23:30:00+08:00'))
    assert asyncio.run(run()) == ['2027-01-01', '2028-12-31']


def test_nested_clock_restores_outer_value():
    with frozen_business_time('2027-01-01T00:00:00+08:00'):
        with frozen_business_time('2028-01-01T00:00:00+08:00'):
            assert business_now().year == 2028
        assert business_now().year == 2027
