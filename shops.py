"""Restaurants that subscribe to Aisha (sold through BinaApp).

The Khulafa branches are fixed in branches.py. A subscriber is a row in the `shops` table instead:
its name, its menu, how many tables it has, its staff PIN and the day it is paid until. Aisha, the
cashier screen and the table QR codes then work for it exactly as for a branch, under /b/<code>/...

Shops are made and changed only through /api/admin/shops, which needs the secret key in the
SHOPS_ADMIN_KEY environment variable (BinaApp's onboarding agent holds the same key). Without that
variable the admin API is switched off.
"""
from __future__ import annotations

import hmac
import json
import os
import re
import secrets
import threading
import time
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from fastapi import APIRouter, Body, Header, HTTPException, Request

import db
import speech_guard

router = APIRouter()

MAX_TABLES = 90                      # kds.TABLE_COUNT: table pages exist for T01..T90
MAX_ITEMS = 600
CATEGORIES = ("drink", "rice", "noodle", "bread", "lauk", "other")
GRACE_DAYS = 3                       # a shop keeps working this long after its paid-until day
_CODE_LETTERS = "abcdefghjkmnpqrstuvwxyz23456789"       # no 0/o, 1/l/i: the code is typed on a tablet
_MYT = timezone(timedelta(hours=8))

_lock = threading.Lock()
_cache: dict = {}
_cache_at = 0.0
CACHE_S = 20


def init() -> bool:
    """Create the table (safe to repeat)."""
    conn = db.connect()
    try:
        conn.cursor().execute("""
            CREATE TABLE IF NOT EXISTS shops (
                code TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                menu TEXT NOT NULL DEFAULT '{}',
                menu_version INTEGER NOT NULL DEFAULT 0,
                table_count INTEGER NOT NULL DEFAULT 10,
                pin TEXT NOT NULL,
                paid_until TEXT,
                paused INTEGER NOT NULL DEFAULT 0,
                email TEXT,
                phone TEXT,
                ref TEXT,
                created_at TEXT NOT NULL
            )""")
        conn.commit()
        return True
    finally:
        conn.close()


# ---------------------------------------------------------------- reading

def _row(r) -> dict:
    d = dict(r)
    try:
        d["items"] = json.loads(d.pop("menu") or "{}")
    except ValueError:
        d["items"] = {}
    d["paused"] = bool(d["paused"])
    return d


def _load() -> dict:
    global _cache, _cache_at
    if time.time() - _cache_at < CACHE_S:
        return _cache
    with _lock:
        if time.time() - _cache_at < CACHE_S:
            return _cache
        try:
            conn = db.connect()
            try:
                rows = conn.cursor().execute("SELECT * FROM shops").fetchall()
            finally:
                conn.close()
            _cache = {r["code"]: _row(r) for r in rows}
        except Exception as e:                 # table not there yet, database away: the branches still work
            if "shops" not in str(e).lower():
                print(f"[Shops] could not be read: {e}")
            _cache = _cache or {}
        _cache_at = time.time()
        return _cache


def forget() -> None:
    """The next read comes from the database again."""
    global _cache_at
    _cache_at = 0.0


def get(code) -> Optional[dict]:
    c = str(code or "").strip().lower()
    return _load().get(c) if c else None


def paid(shop: dict) -> bool:
    """Not paused, and paid until today (Malaysia time) or within the days of grace."""
    if shop["paused"] or not shop.get("paid_until"):
        return False
    try:
        until = date.fromisoformat(shop["paid_until"][:10])
    except ValueError:
        return False
    return datetime.now(_MYT).date() <= until + timedelta(days=GRACE_DAYS)


def active(shop: dict) -> bool:
    """Customers can order: paid, and there is a menu."""
    return paid(shop) and bool(shop["items"])


# ---------------------------------------------------------------- the menu

def clean_items(items) -> dict:
    """A menu as it arrives ([{name, price, category}]) -> Aisha's menu ({key: {price, pos_name, category, popularity}}).
    Lines without a usable name or price are left out; the same name twice keeps the first."""
    out: dict = {}
    for i in items if isinstance(items, list) else []:
        if not isinstance(i, dict):
            continue
        name = re.sub(r"\s+", " ", str(i.get("name") or "")).strip()[:60]
        key = re.sub(r"[^a-z0-9.&+'() -]", "", name.lower()).strip()
        try:
            price = round(float(i.get("price")), 2)
        except (TypeError, ValueError):
            continue
        if not key or key in out or not 0 < price < 10000 or speech_guard.bad(name):
            continue
        cat = str(i.get("category") or "").strip().lower()
        out[key] = {"price": price, "pos_name": name, "category": cat if cat in CATEGORIES else "other", "popularity": 0}
        if len(out) >= MAX_ITEMS:
            break
    return out


# ---------------------------------------------------------------- writing

def _new_code(taken) -> str:
    import branches
    for _ in range(50):
        code = "".join(secrets.choice(_CODE_LETTERS) for _ in range(6))
        if code not in taken and code not in branches.BRANCHES:
            return code
    raise RuntimeError("no free shop code")


def _new_pin() -> str:
    return f"{secrets.randbelow(900000) + 100000}"


def _tables(n) -> int:
    try:
        return max(1, min(MAX_TABLES, int(n)))
    except (TypeError, ValueError):
        return 10


def _day(s) -> Optional[str]:
    if s in (None, ""):
        return None
    try:
        return date.fromisoformat(str(s)[:10]).isoformat()
    except ValueError:
        raise HTTPException(422, "paid_until must be a date like 2027-01-31")


def _name(s) -> str:
    name = re.sub(r"\s+", " ", str(s or "")).strip()[:60]
    if len(name) < 2 or speech_guard.bad(name):
        raise HTTPException(422, "A restaurant name is needed")
    return name


def create(name, tables=10, email="", phone="", paid_until=None, items=None, ref="") -> dict:
    """A new shop. The same ref (BinaApp's subscription) asked twice gives the first shop back."""
    ref = str(ref or "")[:80]
    forget()
    if ref:
        for s in _load().values():
            if s.get("ref") == ref:
                return s
    code = _new_code(_load())
    menu = clean_items(items)
    conn = db.connect()
    try:
        conn.cursor().execute(
            "INSERT INTO shops (code, name, menu, menu_version, table_count, pin, paid_until, paused, email, phone, ref, created_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?)",
            (code, _name(name), json.dumps(menu, ensure_ascii=False), 1 if menu else 0, _tables(tables), _new_pin(),
             _day(paid_until), str(email or "")[:200], str(phone or "")[:40], ref, db.utc_now_str()))
        conn.commit()
    finally:
        conn.close()
    forget()
    return get(code)


def update(code, **changes) -> dict:
    """Change what is given: name, tables, paid_until, paused, items (the whole menu), new_pin=True."""
    forget()
    shop = get(code)
    if not shop:
        raise HTTPException(404, "No such shop")
    sets, vals = [], []
    if "name" in changes:
        sets.append("name = ?"); vals.append(_name(changes["name"]))
    if "tables" in changes:
        sets.append("table_count = ?"); vals.append(_tables(changes["tables"]))
    if "paid_until" in changes:
        sets.append("paid_until = ?"); vals.append(_day(changes["paid_until"]))
    if "paused" in changes:
        sets.append("paused = ?"); vals.append(1 if changes["paused"] else 0)
    if "email" in changes:
        sets.append("email = ?"); vals.append(str(changes["email"] or "")[:200])
    if "phone" in changes:
        sets.append("phone = ?"); vals.append(str(changes["phone"] or "")[:40])
    if changes.get("new_pin"):
        sets.append("pin = ?"); vals.append(_new_pin())
    if "items" in changes:
        menu = clean_items(changes["items"])
        if not menu:
            raise HTTPException(422, "The menu has no usable item (each needs a name and a price)")
        sets += ["menu = ?", "menu_version = ?"]
        vals += [json.dumps(menu, ensure_ascii=False), shop["menu_version"] + 1]
    if sets:
        conn = db.connect()
        try:
            conn.cursor().execute(f"UPDATE shops SET {', '.join(sets)} WHERE code = ?", vals + [shop["code"]])
            conn.commit()
        finally:
            conn.close()
        forget()
    return get(code)


# ---------------------------------------------------------------- admin API (BinaApp's onboarding agent)

def _admin(key: Optional[str]) -> None:
    want = os.environ.get("SHOPS_ADMIN_KEY", "").strip()
    if not want:
        raise HTTPException(503, "Shop admin is not set up (SHOPS_ADMIN_KEY)")
    if not key or not hmac.compare_digest(key.encode(), want.encode()):
        raise HTTPException(401, "Wrong or missing admin key")


def _base(request: Request) -> str:
    base = os.environ.get("PUBLIC_URL", "").strip().rstrip("/") or str(request.base_url).rstrip("/")
    if request.headers.get("x-forwarded-proto") == "https":
        base = base.replace("http://", "https://", 1)
    return base


def _json(shop: dict, request: Request, menu: bool = False) -> dict:
    base, code = _base(request), shop["code"]
    out = {
        "code": code, "name": shop["name"], "tables": shop["table_count"], "pin": shop["pin"],
        "paid_until": shop["paid_until"], "paused": shop["paused"], "active": active(shop),
        "items_count": len(shop["items"]), "email": shop.get("email") or "", "phone": shop.get("phone") or "",
        "ref": shop.get("ref") or "", "created_at": shop["created_at"],
        "links": {
            "cashier": f"{base}/cashier?branch={code}",
            # The cashier screen with its "Pasang app" button: installs under the shop's own name.
            "install": f"{base}/cashier?branch={code}&install=1",
            "qr_sheet": f"{base}/qr?branch={code}",
            "apk": f"{base}/download/aisha-cashier.apk",
            "first_table": f"{base}/b/{code}/table/T01",
        },
    }
    if menu:
        out["items"] = [{"name": v["pos_name"], "price": v["price"], "category": v["category"]} for v in shop["items"].values()]
    return out


@router.get("/api/admin/shops")
def admin_list(request: Request, x_admin_key: Optional[str] = Header(None)):
    _admin(x_admin_key)
    forget()
    return {"shops": [_json(s, request) for s in sorted(_load().values(), key=lambda s: s["created_at"])]}


@router.post("/api/admin/shops")
def admin_create(request: Request, body: dict = Body(...), x_admin_key: Optional[str] = Header(None)):
    _admin(x_admin_key)
    shop = create(body.get("name"), body.get("tables", 10), body.get("email"), body.get("phone"),
                  body.get("paid_until"), body.get("items"), body.get("ref"))
    return _json(shop, request, menu=True)


@router.get("/api/admin/shops/{code}")
def admin_get(code: str, request: Request, x_admin_key: Optional[str] = Header(None)):
    _admin(x_admin_key)
    forget()
    shop = get(code)
    if not shop:
        raise HTTPException(404, "No such shop")
    return _json(shop, request, menu=True)


@router.put("/api/admin/shops/{code}")
def admin_update(code: str, request: Request, body: dict = Body(...), x_admin_key: Optional[str] = Header(None)):
    _admin(x_admin_key)
    allowed = ("name", "tables", "paid_until", "paused", "email", "phone", "items", "new_pin")
    return _json(update(code, **{k: v for k, v in body.items() if k in allowed}), request, menu=True)
