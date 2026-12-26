"""
Database connection layer.

- DATABASE_URL set   -> Postgres (Render Postgres khulafa-voice-order-db),
                       tables live in the `bistro` schema.
- DATABASE_URL unset -> local SQLite file khulafa_bistro.db (tests, local dev).

The Postgres connection mimics the small part of the sqlite3 API this app
uses (cursor/execute/fetchone/fetchall/lastrowid/commit/rowcount, rows that
work as row["col"], row[0] and dict(row)), so route code stays the same.
Queries are written once with `?` placeholders and portable SQL
(ON CONFLICT ... DO NOTHING / DO UPDATE, no date('now') etc.).

Postgres errors are re-raised as sqlite3.IntegrityError / OperationalError
so existing `except sqlite3.IntegrityError` handlers keep working.
Postgres connections run in autocommit mode: each statement is saved on
its own, like the old code effectively behaved, and a failed statement
never leaves the connection stuck in an aborted transaction.
"""
from __future__ import annotations

import atexit
import os
import re
import sqlite3
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path

SQLITE_PATH = "khulafa_bistro.db"
SCHEMA_FILE = Path(__file__).parent / "postgres_schema.sql"
PG_SCHEMA = "bistro"

# Malaysia time (UTC+8, no daylight saving). Timestamps are stored in UTC.
MYT = timezone(timedelta(hours=8))


def database_url() -> str:
    return os.environ.get("DATABASE_URL", "").strip()


def is_postgres() -> bool:
    return bool(database_url())


# ---------------------------------------------------------------- helpers

def utc_str(dt: datetime) -> str:
    """UTC 'YYYY-MM-DD HH:MM:SS' — the format both databases store and compare."""
    if dt.tzinfo is not None:
        dt = dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt.strftime("%Y-%m-%d %H:%M:%S")


def utc_now_str(**delta) -> str:
    return utc_str(datetime.now(timezone.utc) + timedelta(**delta))


def myt_day_bounds_utc(day: date | None = None) -> tuple[str, str]:
    """Start/end (UTC strings) of a Malaysia calendar day; default today."""
    if day is None:
        day = datetime.now(MYT).date()
    start = datetime(day.year, day.month, day.day, tzinfo=MYT)
    return utc_str(start), utc_str(start + timedelta(days=1))


def myt_month_bounds_utc(year: int, month: int) -> tuple[str, str]:
    start = datetime(year, month, 1, tzinfo=MYT)
    end = datetime(year + (month == 12), month % 12 + 1, 1, tzinfo=MYT)
    return utc_str(start), utc_str(end)


# ---------------------------------------------------------------- connect

def connect():
    """Open a connection. Caller closes it (close() returns it to the pool)."""
    if is_postgres():
        return PgConnection(_get_pool().getconn())
    conn = sqlite3.connect(SQLITE_PATH, timeout=15)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def transaction(conn):
    """All-or-nothing block: the statements inside are saved together or not at all,
    and other screens never see a half-written order."""
    if isinstance(conn, PgConnection):
        with conn._raw.transaction():
            yield conn
        return
    try:
        yield conn
        conn.commit()
    except BaseException:
        conn.rollback()
        raise


# ---------------------------------------------------------------- Postgres

_pool = None
_pool_lock = threading.Lock()


def _configure(conn) -> None:
    conn.autocommit = True
    # Session-pooler / direct connections: make sure we land in our schema
    # and store CURRENT_TIMESTAMP in UTC, same as SQLite did.
    conn.execute(f"SET search_path TO {PG_SCHEMA}, public")
    conn.execute("SET timezone TO 'UTC'")


def _get_pool():
    global _pool
    if _pool is None:
        with _pool_lock:
            if _pool is None:
                from psycopg_pool import ConnectionPool

                _pool = ConnectionPool(
                    database_url(),
                    min_size=1,
                    max_size=int(os.environ.get("DB_POOL_MAX", "10")),
                    timeout=float(os.environ.get("DB_POOL_WAIT_S", "10")),   # a busy moment waits, never hangs
                    kwargs={"prepare_threshold": None},  # safe with Supabase pooler
                    configure=_configure,
                    check=ConnectionPool.check_connection,
                    open=True,
                )
                atexit.register(close_pool)
    return _pool


def close_pool() -> None:
    global _pool
    if _pool is not None:
        _pool.close()
        _pool = None


class Row(tuple):
    """Tuple that also answers row['column'], .keys() and dict(row) — like sqlite3.Row."""

    def __new__(cls, values, names):
        obj = super().__new__(cls, values)
        obj._names = names
        obj._index = {n: i for i, n in enumerate(names)}
        return obj

    def __getitem__(self, key):
        if isinstance(key, str):
            return tuple.__getitem__(self, self._index[key])
        return tuple.__getitem__(self, key)

    def keys(self):
        return list(self._names)


def _to_py(v):
    # Return the same Python types SQLite gave the app.
    if isinstance(v, datetime):
        if v.tzinfo is not None:
            v = v.astimezone(timezone.utc).replace(tzinfo=None)
        return v.strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(v, date):
        return v.isoformat()
    if isinstance(v, Decimal):
        return int(v) if v == v.to_integral_value() else float(v)
    return v


_INSERT_RE = re.compile(r"^\s*INSERT\s+INTO\s+([A-Za-z_][A-Za-z0-9_]*)", re.I)
# Tables whose primary key is not an `id` column (no RETURNING id for them).
_NO_ID_TABLES = {"settings", "shops"}


def translate(sql: str, has_params: bool) -> tuple[str, bool]:
    """sqlite-style SQL -> Postgres. Returns (sql, wants_returning_id)."""
    if has_params:
        sql = sql.replace("%", "%%").replace("?", "%s")
    wants_id = False
    m = _INSERT_RE.match(sql)
    if m and m.group(1).lower() not in _NO_ID_TABLES and not re.search(r"\bRETURNING\b", sql, re.I):
        sql = sql.rstrip().rstrip(";") + " RETURNING id"
        wants_id = True
    return sql, wants_id


def _map_error(e):
    import psycopg

    if isinstance(e, psycopg.IntegrityError):
        return sqlite3.IntegrityError(str(e))
    return sqlite3.OperationalError(str(e))


class PgCursor:
    def __init__(self, conn: "PgConnection"):
        self._conn = conn
        self._cur = conn._raw.cursor()
        self.lastrowid = None
        self.rowcount = -1
        self.description = None
        self._prefetched = None

    def execute(self, sql, params=None):
        import psycopg

        sql2, wants_id = translate(sql, params is not None)
        try:
            self._cur.execute(sql2, tuple(params) if params is not None else None)
        except psycopg.Error as e:
            raise _map_error(e) from e
        self.rowcount = self._cur.rowcount
        self.description = self._cur.description
        self._prefetched = None
        if wants_id:
            row = self._cur.fetchone() if self._cur.description else None
            self.lastrowid = row[0] if row else None
            self._prefetched = []
        return self

    def executemany(self, sql, seq):
        for params in seq:
            self.execute(sql, params)
        return self

    def _wrap(self, raw):
        names = [d.name for d in self._cur.description]
        return Row(tuple(_to_py(v) for v in raw), names)

    def fetchone(self):
        if self._prefetched is not None or self._cur.description is None:
            return None
        raw = self._cur.fetchone()
        return self._wrap(raw) if raw is not None else None

    def fetchall(self):
        if self._prefetched is not None or self._cur.description is None:
            return []
        return [self._wrap(r) for r in self._cur.fetchall()]

    def __iter__(self):
        return iter(self.fetchall())

    def close(self):
        self._cur.close()


class PgConnection:
    def __init__(self, raw):
        self._raw = raw
        self._closed = False
        self.row_factory = None  # accepted and ignored (rows already act like sqlite3.Row)

    def cursor(self):
        return PgCursor(self)

    def execute(self, sql, params=None):
        return self.cursor().execute(sql, params)

    def executemany(self, sql, seq):
        return self.cursor().executemany(sql, seq)

    def commit(self):
        pass  # autocommit

    def rollback(self):
        pass  # autocommit

    def close(self):
        if not self._closed:
            self._closed = True
            _get_pool().putconn(self._raw)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()
        return False


def init_postgres_schema() -> None:
    """Create the bistro tables/seed rows in Postgres (idempotent)."""
    sql = SCHEMA_FILE.read_text()
    pool = _get_pool()
    raw = pool.getconn()
    try:
        raw.execute(sql)
    finally:
        pool.putconn(raw)
