"""Aisha (the voice waiter) at a MejaPOS table.

MejaPOS is only a *customer* of the running voice service: it shows Aisha's own page and passes the
conversation on, exactly as a phone at a table would. Nothing in the voice app is changed, and no order
from here ever reaches the voice app's cashier screen, kitchen screen or Telegram: when the customer
confirms, the order is booked in MejaPOS instead (bill + kitchen tickets by station).
"""
from __future__ import annotations

import importlib.util
import json
import os
import re
import threading
import time
from pathlib import Path

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from . import orders as svc
from .api_io import _qr_table, place_outside_order
from .database import get_db
from .security import Ctx, audit, client_ip, ctx, limiter

router = APIRouter()
ROOT = Path(__file__).parent.parent                      # the voice app's files live beside cloudpos/
SHOPS = {"bistro": ("Khulafa Bistro", "menu_pos.json"), "vista": ("Khulafa Vista Alam", "menus/vista.json"),
         "sek6": ("Restoran Hj Sharfuddin Sek 6", "menus/sek6.json"), "jakel": ("Nasi Kandar Khulafa Sek 7", "menus/jakel.json")}
# an outlet the owner already made under their own spelling ("Reatoran haji sharfuddin sek 6") is that shop
SHOP_WORDS = {"bistro": ("bistro",), "vista": ("vista",), "sek6": ("sek 6", "sek6", "seksyen 6", "sharfuddin"),
              "jakel": ("sek 7", "sek7", "seksyen 7", "jakel")}
CATEGORIES = {"drink": ("Minuman", "Drinks"), "rice": ("Nasi", "Kitchen"), "noodle": ("Mee", "Kitchen"), "bread": ("Roti", "Kitchen"),
              "lauk": ("Lauk", "Kitchen"), "other": ("Lain-lain", "Kitchen")}


def voice_url() -> str:
    return os.environ.get("CLOUDPOS_AISHA_URL", "https://khulafa-voice-bot.onrender.com").rstrip("/")


_http = httpx.Client(timeout=httpx.Timeout(30.0, connect=10.0), follow_redirects=False,
                     headers={"User-Agent": "MejaPOS-Aisha/1"})
_lock = threading.Lock()
_page_cache: dict[str, tuple[float, str]] = {}
_audio_cache: dict[str, tuple[bytes, str]] = {}
_menu_cache: dict[str, dict] = {}


def shop_of(outlet: m.Outlet) -> str:
    b = str((outlet.settings or {}).get("aisha_branch") or "")
    return b if b in SHOPS else ""


# ------------------------------------------------------------ the menu Aisha knows

def aisha_menu(shop: str) -> dict:
    """The exact menu Aisha answers from at that shop: {name: {"price", "category", "takeaway_price"?}}.
    Read with the voice app's own menu loader, so the two can never disagree about what is on the menu."""
    if shop not in SHOPS:
        raise HTTPException(422, "Choose which shop's Aisha to use first")
    if shop in _menu_cache:
        return _menu_cache[shop]
    spec = importlib.util.spec_from_file_location(f"cloudpos_menu_{shop}", ROOT / "order_engine.py")
    mod = importlib.util.module_from_spec(spec)
    if shop != "bistro":
        mod.BRANCH_MENU_FILE = SHOPS[shop][1]
    try:
        spec.loader.exec_module(mod)
    except Exception as e:
        raise HTTPException(503, f"Aisha's menu for this shop could not be read: {e}")
    _menu_cache[shop] = dict(mod.MENU)
    return _menu_cache[shop]


def _price(row) -> tuple[int, int | None]:
    tp = row.get("takeaway_price")
    return round(float(row["price"]) * 100), round(float(tp) * 100) if tp is not None else None


def import_menu(db: Session, outlet: m.Outlet, shop: str) -> dict:
    """Every item Aisha can take at that shop is put on the outlet's menu at that shop's exact price.
    An item the outlet already has under the same name gets the shop's price; nothing is ever removed."""
    menu = aisha_menu(shop)
    oid = outlet.id
    stations = {s.name: s.id for s in db.scalars(select(m.Station).where(m.Station.outlet_id == oid, m.Station.active.is_(True)))}
    cats = {svc.norm(c.name): c for c in db.scalars(select(m.Category).where(m.Category.outlet_id == oid))}
    by_name, other_names = {}, set()
    for i in db.scalars(select(m.Item).where(m.Item.outlet_id == oid, m.Item.active.is_(True))):
        by_name[svc.norm(i.name)] = i
        other_names.update(svc.norm(a) for a in (i.aliases or "").split(",") if a.strip())
    added = repriced = same = 0
    for n, (key, row) in enumerate(sorted(menu.items())):
        price, tp = _price(row)
        have = by_name.get(svc.norm(key))
        if have:
            if (have.price, have.takeaway_price) != (price, tp):
                have.price, have.takeaway_price = price, tp
                repriced += 1
            else:
                same += 1
            continue
        if svc.norm(key) in other_names:                 # the outlet calls one of its own items by this name
            same += 1
            continue
        cat_name, station = CATEGORIES.get(row.get("category"), CATEGORIES["other"])
        cat = cats.get(svc.norm(cat_name))
        if not cat:
            cat = m.Category(outlet_id=oid, name=cat_name, sort=len(cats) + 1, station_id=stations.get(station))
            db.add(cat)
            db.flush()
            cats[svc.norm(cat_name)] = cat
        item = m.Item(outlet_id=oid, category_id=cat.id, name=key.title()[:120], price=price, takeaway_price=tp, sort=n)
        db.add(item)
        by_name[svc.norm(key)] = item
        added += 1
    if added or repriced:
        outlet.menu_version = (outlet.menu_version or 0) + 1
    return {"added": added, "repriced": repriced, "already_right": same, "total": len(menu)}


# ------------------------------------------------------------ dashboard set-up

def _status(db: Session, outlet: m.Outlet) -> dict:
    shop = shop_of(outlet)
    out = {"shop": shop, "shops": [{"id": k, "name": v[0]} for k, v in SHOPS.items()], "missing": None}
    if shop:
        by_name, other_names = {}, set()
        for i in db.scalars(select(m.Item).where(m.Item.outlet_id == outlet.id, m.Item.active.is_(True))):
            by_name[svc.norm(i.name)] = i
            other_names.update(svc.norm(a) for a in (i.aliases or "").split(",") if a.strip())
        menu = aisha_menu(shop)
        out["menu_size"] = len(menu)
        out["missing"] = sum(1 for k in menu if svc.norm(k) not in by_name and svc.norm(k) not in other_names)
        out["price_differs"] = sum(1 for k, row in menu.items() if svc.norm(k) in by_name
                                   and (by_name[svc.norm(k)].price, by_name[svc.norm(k)].takeaway_price) != _price(row))
    return out


@router.get("/api/admin/aisha")
def aisha_get(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    return _status(db, c.outlet)


@router.put("/api/admin/aisha")
def aisha_put(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("settings.edit")
    shop = str(body.get("shop") or "")
    if shop and shop not in SHOPS:
        raise HTTPException(422, "Unknown shop")
    o = db.get(m.Outlet, c.outlet.id)
    s = dict(o.settings or {})
    s.pop("aisha_branch", None)
    if shop:
        s["aisha_branch"] = shop
    o.settings = s
    audit(db, c, o.id, "settings", f"Aisha at the table: {SHOPS[shop][0] if shop else 'switched off'}")
    db.commit()
    return _status(db, o)


@router.post("/api/admin/aisha/import")
def aisha_import(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("menu.edit")
    o = db.get(m.Outlet, c.outlet.id)
    r = import_menu(db, o, shop_of(o))
    audit(db, c, o.id, "menu", f"Copied Aisha's menu ({SHOPS[shop_of(o)][0]}): {r['added']} added, {r['repriced']} price(s) changed")
    db.commit()
    return {**r, **_status(db, o)}


@router.post("/api/admin/aisha/shops")
def aisha_add_shops(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """The owner's shortcut: one outlet per shop Aisha serves, each with that shop's own menu and prices."""
    from .api_admin import _check_pin, seed_outlet
    if not c.user:
        raise HTTPException(403, "Only the owner can add outlets")
    pin = _check_pin(body.get("pin"))
    mine = list(db.scalars(select(m.Outlet).where(m.Outlet.business_id == c.user.business_id, m.Outlet.active.is_(True)).order_by(m.Outlet.id)))
    out = []
    for shop, (name, _) in SHOPS.items():
        # every outlet that is this shop: set to it already (the owner may run two outlets on one shop's menu),
        # or named like it; a new outlet only when there is none at all
        todo = [(x, False) for x in mine if shop_of(x) == shop or (not shop_of(x) and (
            svc.norm(x.name) == svc.norm(name) or any(w in svc.norm(x.name) for w in SHOP_WORDS[shop])))]
        if not todo:
            todo = [(seed_outlet(db, c.user.business_id, name, c.who, pin), True)]
        for o, new in todo:
            s = dict(o.settings or {})
            s["aisha_branch"] = shop
            o.settings = s
            db.flush()
            r = import_menu(db, o, shop)
            audit(db, c, o.id, "menu", f"{'Outlet added with' if new else 'Outlet updated to'} the menu of {name}: "
                                       f"{r['added']} added, {r['repriced']} price(s) changed")
            out.append({"shop": shop, "name": o.name, "code": o.code, "new": new, **r})
    db.commit()
    return {"outlets": out}


# ------------------------------------------------------------ the customer's page

_SHIM = """<script>(function(){var k=new URLSearchParams(location.search).get('k')||'';var f=window.fetch;
window.fetch=function(u,o){if(typeof u==='string'&&(u.indexOf('/api/voice/')===0||u==='/api/branches'))
u='/api/aisha/'+encodeURIComponent(k)+u.slice(4);return f.call(this,u,o);};
var shop=%s;document.addEventListener('DOMContentLoaded',function(){document.title='Aisha - '+shop;
document.querySelectorAll('.splash-title').forEach(function(e){e.textContent=shop;});});})();</script>
<style>#successTrack{display:none!important}</style>"""


def _voice_page(shop: str) -> str:
    """Aisha's page as the voice service serves it right now (so it always matches that service), kept 5 minutes."""
    hit = _page_cache.get(shop)
    if hit and time.time() - hit[0] < 300:
        return hit[1]
    html = ""
    try:
        r = _http.get(voice_url() + ("/table/T01" if shop == "bistro" else f"/b/{shop}/table/T01"))
        if r.status_code == 200 and "/api/voice/chat" in r.text:
            html = r.text
    except httpx.HTTPError:
        pass
    if not html:
        if hit:
            return hit[1]
        try:
            html = (ROOT / "static" / "voice.html").read_text(encoding="utf-8")
        except OSError:
            raise HTTPException(503, "Aisha is not reachable right now. Please order from the menu or call the staff.")
    _page_cache[shop] = (time.time(), html)
    return html


def _table(db: Session, token: str) -> tuple[m.DiningTable, m.Outlet, str]:
    t, outlet = _qr_table(db, token)
    shop = shop_of(outlet)
    if not shop:
        raise HTTPException(404, "Voice ordering is not switched on here. Please order from the menu.")
    return t, outlet, shop


@router.get("/b/{shop}/table/{label}")
def aisha_page(shop: str, label: str, k: str = "", db: Session = Depends(get_db)):
    t, outlet, real = _table(db, k)
    if shop != real:
        raise HTTPException(404, "This link is out of date. Please scan the table's QR code again.")
    html = _voice_page(shop)
    shim = _SHIM % json.dumps(outlet.name).replace("</", "<\\/")
    html, n = re.subn(r"(<head[^>]*>)", lambda mo: mo.group(1) + shim, html, count=1, flags=re.I)
    if not n:
        html = shim + html
    return HTMLResponse(html, headers={"Cache-Control": "no-store"})


def _pass_on(method: str, path: str, **kw) -> Response:
    try:
        r = _http.request(method, voice_url() + path, **kw)
    except httpx.HTTPError:
        raise HTTPException(502, "Aisha is not reachable right now")
    return Response(r.content, status_code=r.status_code, media_type=r.headers.get("content-type", "application/json"))


@router.get("/api/aisha/{k}/branches")
def aisha_branches(k: str, db: Session = Depends(get_db)):
    _, outlet, shop = _table(db, k)
    return {"default": "bistro", "branches": [{"id": shop, "name": outlet.name, "ready": True}]}


@router.get("/api/aisha/{k}/voice/greeting")
def aisha_greeting(k: str, db: Session = Depends(get_db)):
    _table(db, k)
    return _pass_on("GET", "/api/voice/greeting")


@router.post("/api/aisha/{k}/voice/chat")
def aisha_chat(k: str, request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    t, _, shop = _table(db, k)
    if not limiter.check(f"aisha:{k}", 40, 60) or not limiter.check("aishaip:" + client_ip(request), 80, 60):
        raise HTTPException(429, "Too many messages. Please wait a moment.")
    body = dict(body)
    body["branch"] = shop                                   # always this outlet's shop, whatever the phone says
    body["table_number"] = ("MP-" + t.name)[:12]            # marks the line as MejaPOS in Aisha's record
    return _pass_on("POST", "/api/voice/chat", json=body)


@router.post("/api/aisha/{k}/voice/order")
def aisha_order(k: str, request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    """The customer confirmed. Booked in MejaPOS only - the voice service is not told about this order."""
    t, outlet, shop = _table(db, k)
    s = outlet.settings or {}
    if not s.get("qr_ordering", True):
        return {"status": "error", "message": "Ordering by phone is closed right now"}
    if not limiter.check(f"aishaorder:{k}", 8, 300) or not limiter.check("aishaorderip:" + client_ip(request), 20, 300):
        raise HTTPException(429, "Too many orders in a short time. Please call the staff.")
    lines = []
    try:
        for i in (body.get("items") or [])[:100]:
            item = svc.find_item(db, outlet.id, name=str(i.get("name") or ""))
            mods = i.get("modifiers") or []
            mods = [mods] if isinstance(mods, str) else mods if isinstance(mods, list) else []
            try:
                said = round(float(i.get("price") or 0) * 100)
            except (TypeError, ValueError):
                said = 0
            takeaway = item.takeaway_price is not None and item.takeaway_price != item.price and said == item.takeaway_price
            lines.append({"item_id": item.id, "qty": i.get("qty", 1), "takeaway": takeaway,
                          "note": ", ".join(str(x).strip() for x in mods if str(x).strip())[:200]})
        ref = str(body.get("client_key") or "")[:64]
        r = place_outside_order(db, outlet, ref=f"aisha:{t.id}:{ref}" if ref else "", source="voice", order_type="dine_in",
                                table_id=t.id, lines=lines, note=str(body.get("order_note") or "")[:300],
                                auto_send=bool(s.get("qr_auto_accept", True)))
    except HTTPException as e:
        if e.status_code != 422:
            raise
        db.rollback()                                       # nothing of a refused order is kept
        audit(db, None, outlet.id, "voice_refused", f"Table {t.name}: voice order not booked - {e.detail}", who="Aisha")
        db.commit()
        return {"status": "error", "message": str(e.detail)}
    return {"status": "sent", "table": t.name, "branch": shop, "total": r["total"] / 100, "order_id": r["order_id"],
            "order_number": str(r["bill_number"]), "display_no": f"{r['bill_number'] % 1000:03d}",
            "duplicate": bool(r.get("duplicate"))}


# Aisha's recorded voice: the page asks for these by plain path, so they are passed on from the same paths here.
_CLIPS = re.compile(r"^[A-Za-z0-9_,.\-]{1,2000}$")


def _audio(key: str, path: str, params=None) -> Response:
    hit = _audio_cache.get(key)
    if not hit:
        try:
            r = _http.get(voice_url() + path, params=params)
        except httpx.HTTPError:
            raise HTTPException(502, "Aisha is not reachable right now")
        if r.status_code != 200:
            raise HTTPException(404, "no such clip")
        hit = (r.content, r.headers.get("content-type", "audio/wav"))
        with _lock:
            if len(_audio_cache) >= 300:
                _audio_cache.pop(next(iter(_audio_cache)))
            _audio_cache[key] = hit
    return Response(hit[0], media_type=hit[1], headers={"Cache-Control": "public, max-age=86400"})


@router.get("/api/voice/say")
def aisha_say(request: Request, c: str = ""):
    if not _CLIPS.match(c):
        raise HTTPException(404, "no such clip")
    if not limiter.check("say:" + client_ip(request), 120, 60):
        raise HTTPException(429, "Too many requests")
    return _audio("say:" + c, "/api/voice/say", {"c": c})


@router.get("/audio/wavs/{name}")
def aisha_wav(name: str, request: Request):
    if not re.fullmatch(r"[A-Za-z0-9_\-]{1,40}\.wav", name):
        raise HTTPException(404, "no such clip")
    if not limiter.check("say:" + client_ip(request), 120, 60):
        raise HTTPException(429, "Too many requests")
    return _audio("wav:" + name, "/audio/wavs/" + name)
