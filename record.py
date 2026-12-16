"""
A permanent record of every sentence said to Aisha: what the phone heard (every reading it sent),
how the sentence was read, what was written on the order and what Aisha answered.

It is kept in the database, so it survives restarts and new versions (the old record was a file on
the server's own disk, wiped at every new version). It is what shows, the next day, which sentences
Aisha did not understand - the list new fixes are made from. Rows older than KEEP_DAYS are removed.

Nothing here may ever break or slow an order: every function swallows its own errors, and saving
is done after the customer already has the answer.
"""
import json
import threading

import db

KEEP_DAYS = 60
KINDS = ("order", "noise", "unclear", "not_on_menu", "answer", "sent", "question", "other", "no_ai")

_lock = threading.Lock()
_ready = False


def init():
    """Create the table (safe to repeat) and drop rows past KEEP_DAYS. True when the record is usable."""
    global _ready
    with _lock:
        if _ready:
            return True
        try:
            conn = db.connect()
            try:
                key = "id BIGSERIAL PRIMARY KEY" if db.is_postgres() else "id INTEGER PRIMARY KEY AUTOINCREMENT"
                conn.execute(
                    f"CREATE TABLE IF NOT EXISTS aisha_turns ({key}, created_at TEXT NOT NULL, branch TEXT NOT NULL, "
                    "table_number TEXT, kind TEXT, heard TEXT, read_as TEXT, alternatives TEXT, ai TEXT, "
                    "final_order TEXT, reply TEXT)")
                conn.execute("CREATE INDEX IF NOT EXISTS idx_aisha_turns_created ON aisha_turns (created_at)")
                conn.execute("DELETE FROM aisha_turns WHERE created_at < ?", (db.utc_now_str(days=-KEEP_DAYS),))
                conn.commit()
            finally:
                conn.close()
            _ready = True
        except Exception as e:
            print(f"[Record] not available: {e}")
        return _ready


def _forget():
    """After an error the table is checked again on the next use (a fresh database has no table yet)."""
    global _ready
    _ready = False


def kind_of(understood, result):
    """One word for what happened in a turn, for filtering the record."""
    result = result or {}
    if result.get("noise"):
        return "noise"
    if result.get("action") == "confirm_order":
        return "sent"
    if understood is None:
        return "answer"                      # a bare yes / no / "tu je": answered without the AI
    if understood.get("_no_ai"):
        return "no_ai"
    if understood.get("unmatched"):
        return "not_on_menu"
    if understood.get("ops") or result.get("new_items"):
        return "order"
    intent = understood.get("intent")
    if intent in ("unclear", "order", None):
        return "unclear"
    return intent if intent in KINDS else "other"


def _alts(alternatives):
    out = []
    for a in alternatives or []:
        if isinstance(a, dict):
            conf = a.get("confidence")
            out.append({"text": str(a.get("text") or "")[:300],
                        "confidence": round(float(conf), 2) if isinstance(conf, (int, float)) else None})
        else:
            out.append({"text": str(a)[:300], "confidence": None})
    return out[:5]


def save(branch, table, heard, alternatives, understood, result):
    """Write one turn. Called after the answer has gone out; never raises."""
    try:
        if not init():
            return
        result = result or {}
        ai = {k: v for k, v in (understood or {}).items() if k in ("ops", "intent", "unmatched", "noise", "answer", "answer_to_aisha", "_by")}
        read_as = (understood or {}).get("_read_as")
        conn = db.connect()
        try:
            conn.execute(
                "INSERT INTO aisha_turns (created_at, branch, table_number, kind, heard, read_as, alternatives, ai, "
                "final_order, reply) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (db.utc_now_str(), str(branch), str(table or "")[:20], kind_of(understood, result), str(heard or "")[:500],
                 str(read_as)[:500] if read_as and read_as != heard else None,
                 json.dumps(_alts(alternatives), ensure_ascii=False),
                 json.dumps(ai, ensure_ascii=False)[:4000],
                 json.dumps([{"name": i.get("name"), "qty": i.get("qty", 1), "price": i.get("price"),
                              "modifiers": i.get("modifiers") or []} for i in result.get("order") or []],
                            ensure_ascii=False)[:4000],
                 str(result.get("text") or "")[:600]))
            conn.commit()
        finally:
            conn.close()
    except Exception as e:
        _forget()
        print(f"[Record] turn not saved (the order is not affected): {e}")


def _load(text, default):
    try:
        return json.loads(text) if text else default
    except Exception:
        return default


def recent(limit=50, branch=None, kind=None, day=None):
    """The newest turns, newest first. day: a Malaysia date (datetime.date) or None for all days."""
    try:
        if not init():
            return []
        where, params = [], []
        if branch:
            where.append("branch = ?")
            params.append(branch)
        if kind == "problems":
            where.append("kind IN ('unclear', 'not_on_menu', 'noise', 'no_ai')")
        elif kind:
            where.append("kind = ?")
            params.append(kind)
        if day is not None:
            start, end = db.myt_day_bounds_utc(day)
            where.append("created_at >= ? AND created_at < ?")
            params += [start, end]
        sql = ("SELECT id, created_at, branch, table_number, kind, heard, read_as, alternatives, ai, final_order, reply "
               "FROM aisha_turns" + (" WHERE " + " AND ".join(where) if where else "") + " ORDER BY id DESC LIMIT ?")
        params.append(max(1, min(int(limit or 50), 1000)))
        conn = db.connect()
        try:
            rows = conn.execute(sql, tuple(params)).fetchall()
        finally:
            conn.close()
        out = []
        for r in rows:
            out.append({"id": r[0], "timestamp": r[1], "branch": r[2], "table": r[3], "kind": r[4], "heard": r[5],
                        "read_as": r[6], "alternatives": _load(r[7], []), "ai": _load(r[8], {}),
                        "final_order": _load(r[9], []), "aisha_reply": r[10]})
        return out
    except Exception as e:
        _forget()
        print(f"[Record] could not be read: {e}")
        return []


def counts(day=None, branch=None):
    """How many turns of each kind (for the day's summary)."""
    try:
        if not init():
            return {}
        where, params = [], []
        if branch:
            where.append("branch = ?")
            params.append(branch)
        if day is not None:
            start, end = db.myt_day_bounds_utc(day)
            where.append("created_at >= ? AND created_at < ?")
            params += [start, end]
        sql = "SELECT kind, COUNT(*) FROM aisha_turns" + (" WHERE " + " AND ".join(where) if where else "") + " GROUP BY kind"
        conn = db.connect()
        try:
            return {r[0]: int(r[1]) for r in conn.execute(sql, tuple(params)).fetchall()}
        finally:
            conn.close()
    except Exception as e:
        print(f"[Record] could not be counted: {e}")
        return {}
