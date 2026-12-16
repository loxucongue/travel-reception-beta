import os
from functools import lru_cache
from datetime import datetime, timedelta, timezone
from uuid import uuid4

from sqlalchemy import JSON, DateTime, Integer, String, Text, UniqueConstraint, create_engine, func, inspect, select, text
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, sessionmaker


def now():
    return datetime.now(timezone.utc)


def uid():
    return uuid4().hex


class Base(DeclarativeBase):
    pass


class Record(Base):
    """Versioned document store. Immutable event/version kinds are API-enforced."""
    __tablename__ = "records"
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    owner: Mapped[str] = mapped_column(String(64), default="", index=True)
    revision: Mapped[int] = mapped_column(Integer, default=1)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


class Job(Base):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("dedup_key"),)
    id: Mapped[str] = mapped_column(String(64), primary_key=True, default=uid)
    kind: Mapped[str] = mapped_column(String(32), index=True)
    dedup_key: Mapped[str] = mapped_column(String(160))
    owner: Mapped[str] = mapped_column(String(64), index=True)
    status: Mapped[str] = mapped_column(String(24), default="queued", index=True)
    payload: Mapped[dict] = mapped_column(JSON, default=dict)
    result: Mapped[dict] = mapped_column(JSON, default=dict)
    error: Mapped[str] = mapped_column(Text, default="")
    lease_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    available_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=now)


def factory(url=None):
    url = url or os.environ.get("DATABASE_URL", "sqlite:///data/beta.db")
    return _factory(url)


@lru_cache(maxsize=32)
def _factory(url):
    kwargs = {"connect_args": {"check_same_thread": False}} if url.startswith("sqlite") else {}
    engine = create_engine(url, pool_pre_ping=True, **kwargs)
    return engine, sessionmaker(engine, expire_on_commit=False)


def put(db, kind, payload, owner="", id=None):
    item = Record(kind=kind, payload=payload, owner=owner, **({"id": id} if id else {}))
    if kind == 'message' and owner:
        # Conversation writes are serialized by the session lock. An equal
        # timestamp would otherwise sort simultaneous messages by random UUID.
        previous = db.scalar(select(func.max(Record.created_at)).where(
            Record.owner == owner, Record.kind == 'message'))
        stamp = now()
        if previous is not None:
            if previous.tzinfo is None:  # SQLite stores UTC without its offset.
                previous = previous.replace(tzinfo=timezone.utc)
            stamp = max(stamp, previous + timedelta(microseconds=1))
        item.created_at = stamp  # Leave the original occurred_at in the event untouched.
    db.add(item)
    db.flush()
    return item


def public(item):
    timestamp = item.created_at if item.created_at.tzinfo else item.created_at.replace(tzinfo=timezone.utc)
    return {"id": item.id, "kind": item.kind, "owner": item.owner, "revision": item.revision,
            "created_at": timestamp.isoformat(), "data": item.payload}


def initialize(engine):
    Base.metadata.create_all(engine)
    columns = {c['name'] for c in inspect(engine).get_columns('jobs')}
    if 'available_at' not in columns:
        with engine.begin() as db:
            db.execute(text('ALTER TABLE jobs ADD COLUMN available_at TIMESTAMP'))
            db.execute(text('CREATE INDEX IF NOT EXISTS ix_jobs_available_at ON jobs (available_at)'))
