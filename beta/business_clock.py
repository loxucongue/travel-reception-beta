"""Task-local business time; database audit timestamps always remain real time."""
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import datetime, timedelta
from time import monotonic
from zoneinfo import ZoneInfo

_fixed = ContextVar("business_time", default=None)


def business_now():
    value = _fixed.get()
    if callable(value):
        return value()
    return value or datetime.now(ZoneInfo('Asia/Shanghai'))


@contextmanager
def advancing_business_time(instant):
    """Use the original business timestamp plus real processing time, per task."""
    if instant.utcoffset() is None:
        raise ValueError("Business clock requires an explicit timezone")
    start = monotonic()
    token = _fixed.set(lambda: instant + timedelta(seconds=monotonic()-start))
    try:
        yield
    finally:
        _fixed.reset(token)


def business_date():
    """Use one catalogue day for live requests, UTC imports and local timers."""
    return business_now().astimezone(ZoneInfo('Asia/Shanghai')).date()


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
