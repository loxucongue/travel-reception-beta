"""Task-local business time; database audit timestamps always remain real time."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime
from zoneinfo import ZoneInfo

_fixed = ContextVar("business_time", default=None)


def business_now():
    return _fixed.get() or datetime.now(ZoneInfo('Asia/Shanghai'))


@contextmanager
def frozen_business_time(value):
    instant = datetime.fromisoformat(value) if isinstance(value, str) else value
    if instant.tzinfo is None:
        raise ValueError("Business clock requires an explicit timezone")
    token = _fixed.set(instant)
    try:
        yield instant
    finally:
        _fixed.reset(token)
