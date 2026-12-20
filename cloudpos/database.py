"""Database engine and session. Money is always stored as whole sen (integer)."""
from __future__ import annotations

import os
from datetime import datetime, timezone

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, sessionmaker


def _url() -> str:
    url = os.environ.get("CLOUDPOS_DATABASE_URL", "").strip()
    if not url:
        return "sqlite:///cloudpos.db"
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    return url


class Base(DeclarativeBase):
    pass


def make_engine(url: str | None = None):
    url = url or _url()
    if url.startswith("sqlite"):
        from sqlalchemy.pool import StaticPool
        kw = {"connect_args": {"check_same_thread": False, "timeout": 15}}
        if ":memory:" in url or url == "sqlite://":
            kw["poolclass"] = StaticPool
        eng = create_engine(url, **kw)

        @event.listens_for(eng, "connect")
        def _pragmas(dbapi_conn, _):
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA foreign_keys=ON")
            cur.execute("PRAGMA journal_mode=WAL")
            cur.close()
        return eng
    return create_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=10)


engine = make_engine()
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False, autoflush=True)


def init_db() -> None:
    from . import models  # noqa: F401  (registers the tables)
    Base.metadata.create_all(engine)
    _add_missing_columns()


# Columns added after the first release: (table, column, SQL type and default). create_all never alters a table.
NEW_COLUMNS = [("cp_cash_move", "category", "VARCHAR(12) DEFAULT ''"),
               ("cp_business", "status", "VARCHAR(12) DEFAULT 'active'"),
               ("cp_business", "plan", "VARCHAR(60) DEFAULT ''"),
               ("cp_business", "monthly_fee", "INTEGER DEFAULT 0"),
               ("cp_business", "max_outlets", "INTEGER"),
               ("cp_business", "paid_until", "VARCHAR(10) DEFAULT ''"),
               ("cp_business", "phone", "VARCHAR(40) DEFAULT ''"),
               ("cp_business", "note", "VARCHAR(500) DEFAULT ''"),
               ("cp_user", "must_change", "BOOLEAN DEFAULT FALSE")]


def _add_missing_columns() -> None:
    from sqlalchemy import inspect, text
    insp = inspect(engine)
    for table, column, ddl in NEW_COLUMNS:
        if column not in {c["name"] for c in insp.get_columns(table)}:
            with engine.begin() as conn:
                conn.execute(text(f"ALTER TABLE {table} ADD COLUMN {column} {ddl}"))


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def now() -> datetime:
    """UTC, stored without tzinfo (same on SQLite and Postgres)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)
