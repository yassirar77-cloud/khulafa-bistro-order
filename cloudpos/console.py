"""Owner console: for the person who sells MejaPOS, not for a restaurant.

Lists every client (restaurant company), makes new client accounts, keeps each client's plan, fee and
paid-until date, pauses a client who does not pay, and lets the owner open a client's dashboard to help.
Only users of the business that owns the outlets in CLOUDPOS_OWNER_OUTLETS may use it.
"""
from __future__ import annotations

import secrets
from datetime import date, datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import mailer
from . import models as m
from .api_admin import EMAIL_RE, platform_setting, seed_outlet, signup_open
from .database import get_db, now
from .security import Ctx, audit, ctx, hash_password, is_platform_owner, issue_token, owner_business_ids

router = APIRouter()
PIN_LEN = 6


def owner(c: Ctx = Depends(ctx), db: Session = Depends(get_db)) -> Ctx:
    """The MejaPOS owner, signed in to the dashboard or through their Claude connector."""
    if c.token_kind not in ("user", "claude") or not is_platform_owner(db, c.user):
        raise HTTPException(403, "Only the MejaPOS owner can use the Owner console")
    return c


def dashboard_owner(c: Ctx = Depends(owner)) -> Ctx:
    """Things that hand out passwords or open a client's dashboard: only from the dashboard itself, never through Claude."""
    if c.token_kind != "user":
        raise HTTPException(403, "Do this in the Owner console of the dashboard")
    return c


def _today(c: Ctx) -> date:
    return (now() + timedelta(minutes=c.outlet.tz_offset_min or 0)).date()


def _client(db: Session, bid: int, c: Ctx, own_ok: bool = False) -> m.Business:
    biz = db.get(m.Business, bid)
    if not biz:
        raise HTTPException(404, "Client not found")
    if not own_ok and biz.id in owner_business_ids(db):
        raise HTTPException(409, "This is your own business")
    return biz


def _log_all(db: Session, biz: m.Business, action: str, detail: str):
    for oid in db.scalars(select(m.Outlet.id).where(m.Outlet.business_id == biz.id)):
        audit(db, None, oid, action, detail, who="MejaPOS supplier")


def _temp_password() -> str:
    words = ["meja", "nasi", "roti", "teh", "kopi", "mee", "ayam", "ikan", "susu", "limau"]
    return f"{secrets.choice(words)}-{secrets.choice(words)}-{secrets.randbelow(9000) + 1000}"


def _pin() -> str:
    while True:
        p = "".join(secrets.choice("0123456789") for _ in range(PIN_LEN))
        if len(set(p)) > 2 and p not in "0123456789" and p not in "9876543210":
            return p


def _money(v) -> int:
    try:
        x = round(float(v or 0) * 100)
    except (TypeError, ValueError):
        raise HTTPException(422, "Monthly fee must be a number in RM")
    if x < 0 or x > 10 ** 8:
        raise HTTPException(422, "Monthly fee is not right")
    return x


def _day(v) -> str:
    v = str(v or "").strip()
    if not v:
        return ""
    try:
        return datetime.strptime(v, "%Y-%m-%d").strftime("%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "Paid until must look like 2027-01-31")


def _max(v):
    if v in (None, "", 0, "0"):
        return None
    try:
        n = int(v)
    except (TypeError, ValueError):
        raise HTTPException(422, "Shops allowed must be a number")
    if not 1 <= n <= 500:
        raise HTTPException(422, "Shops allowed must be between 1 and 500")
    return n


def _apply_plan(biz: m.Business, body: dict):
    if "name" in body:
        name = str(body.get("name") or "").strip()
        if not name:
            raise HTTPException(422, "Enter the client's name")
        biz.name = name[:120]
    if "plan" in body:
        biz.plan = str(body.get("plan") or "").strip()[:60]
    if "monthly_fee" in body:
        biz.monthly_fee = _money(body.get("monthly_fee"))
    if "max_outlets" in body:
        biz.max_outlets = _max(body.get("max_outlets"))
    if "paid_until" in body:
        biz.paid_until = _day(body.get("paid_until"))
    if "phone" in body:
        biz.phone = str(body.get("phone") or "").strip()[:40]
    if "note" in body:
        biz.note = str(body.get("note") or "").strip()[:500]


def _row(db: Session, biz: m.Business, today: date, mine: set[int]) -> dict:
    outlets = list(db.scalars(select(m.Outlet).where(m.Outlet.business_id == biz.id, m.Outlet.active.is_(True)).order_by(m.Outlet.id)))
    ids = [o.id for o in outlets] or [-1]
    since = now() - timedelta(days=30)
    sales, bills = db.execute(select(func.coalesce(func.sum(m.Order.total), 0), func.count(m.Order.id)).where(
        m.Order.outlet_id.in_(ids), m.Order.status == "paid", m.Order.closed_at >= since)).one()
    last = db.scalar(select(func.max(m.Order.opened_at)).where(m.Order.outlet_id.in_(ids)))
    users = list(db.scalars(select(m.User).where(m.User.business_id == biz.id).order_by(m.User.id)))
    overdue = bool(biz.paid_until) and biz.paid_until < today.isoformat()
    return {"id": biz.id, "name": biz.name, "mine": biz.id in mine, "status": biz.status or "active", "plan": biz.plan or "",
            "monthly_fee": biz.monthly_fee or 0, "max_outlets": biz.max_outlets, "paid_until": biz.paid_until or "",
            "overdue": overdue, "phone": biz.phone or "", "note": biz.note or "",
            "since": biz.created_at.strftime("%Y-%m-%d") if biz.created_at else "",
            "owners": [{"email": u.email, "name": u.name, "active": u.active, "must_change": u.must_change} for u in users],
            "outlets": [{"name": o.name, "code": o.code} for o in outlets],
            "sales_30d": int(sales or 0), "bills_30d": int(bills or 0),
            "last_order": last.strftime("%Y-%m-%d") if last else ""}


@router.get("/api/console/clients")
def clients(c: Ctx = Depends(owner), db: Session = Depends(get_db)):
    mine, today = owner_business_ids(db), _today(c)
    rows = [_row(db, b, today, mine) for b in db.scalars(select(m.Business).order_by(m.Business.id))]
    others = [r for r in rows if not r["mine"]]
    live = [r for r in others if r["status"] == "active"]
    return {"clients": sorted(rows, key=lambda r: (not r["mine"], r["status"] != "active", r["name"].lower())),
            "total": len(others), "active": len(live), "paused": len(others) - len(live),
            "overdue": sum(1 for r in live if r["overdue"]), "monthly_income": sum(r["monthly_fee"] for r in live),
            "sales_30d": sum(r["sales_30d"] for r in others), "signup_open": signup_open(db),
            "today": today.isoformat()}


def _welcome(db: Session, outlet: m.Outlet, email: str, name: str, password: str, pin: str, site: str) -> dict:
    text = (f"Selamat datang ke MejaPOS, {name or email}!\n\n"
            f"Dashboard (owner): {site}\n  E-mail: {email}\n  Password: {password}\n  (You will choose your own password the first time you sign in.)\n\n"
            f"Till for cashiers: {site}/till\n  Outlet code: {outlet.code}\n  Manager PIN: {pin}\n\n"
            "Start with Menu > Items, then Settings > Printer settings. The user manual is under Help.\n")
    html = "<pre style='font:15px/1.5 monospace'>" + text.replace("&", "&amp;").replace("<", "&lt;") + "</pre>"
    log = m.EmailLog(outlet_id=outlet.id, kind="welcome", to=email, subject="Your MejaPOS account")
    db.add(log)
    db.commit()
    status = mailer.deliver(log.id, [email], "Your MejaPOS account", text, html, "mejapos-login.txt", text,
                            mailer.mail_from("MejaPOS"), tries=1, wait=0)
    db.refresh(log)
    return {"status": status, "error": log.error}


def _site(request: Request) -> str:
    url = str(request.base_url).rstrip("/")
    return url if any(x in url for x in ("localhost", "127.0.0.1", "testserver")) else url.replace("http://", "https://")


@router.post("/api/console/clients")
def new_client(request: Request, body: dict = Body(...), c: Ctx = Depends(dashboard_owner), db: Session = Depends(get_db)):
    restaurant = str(body.get("restaurant") or "").strip()
    email = str(body.get("email") or "").strip().lower()
    name = str(body.get("owner_name") or "").strip()[:120]
    if not restaurant:
        raise HTTPException(422, "Enter the restaurant name")
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter the owner's e-mail address")
    if db.scalar(select(m.User.id).where(m.User.email == email)):
        raise HTTPException(409, "This e-mail already has a MejaPOS account")
    biz = m.Business(name=restaurant[:120])
    _apply_plan(biz, {k: body[k] for k in ("plan", "monthly_fee", "paid_until", "phone", "note") if k in body})
    db.add(biz)
    db.flush()
    password, pin = _temp_password(), _pin()
    db.add(m.User(business_id=biz.id, email=email, name=name, password_hash=hash_password(password), must_change=True))
    outlet = seed_outlet(db, biz.id, restaurant, name or "Manager", pin)
    db.add(m.ReportEmail(outlet_id=outlet.id, email=email))
    biz.max_outlets = _max(body.get("max_outlets"))
    db.flush()
    audit(db, None, outlet.id, "account", f"Account made by the MejaPOS supplier ({c.who})", who="MejaPOS supplier")
    db.commit()
    site = _site(request)
    mail = _welcome(db, outlet, email, name, password, pin, site) if body.get("send_email", True) else {"status": "not_sent", "error": ""}
    return {"id": biz.id, "email": mail,
            "login": {"site": site, "email": email, "password": password, "outlet_code": outlet.code, "pin": pin, "till": site + "/till"}}


@router.put("/api/console/clients/{bid}")
def edit_client(bid: int, body: dict = Body(...), c: Ctx = Depends(owner), db: Session = Depends(get_db)):
    biz = _client(db, bid, c, own_ok=True)
    _apply_plan(biz, body)
    db.commit()
    return _row(db, biz, _today(c), owner_business_ids(db))


@router.post("/api/console/clients/{bid}/paid")
def mark_paid(bid: int, body: dict = Body(default={}), c: Ctx = Depends(owner), db: Session = Depends(get_db)):
    biz = _client(db, bid, c)
    months = body.get("months", 1) if isinstance(body, dict) else 1
    if not isinstance(months, int) or not 1 <= months <= 24:
        raise HTTPException(422, "Months must be 1 to 24")
    start = max(_today(c), date.fromisoformat(biz.paid_until)) if biz.paid_until else _today(c)
    y, mo = divmod(start.month - 1 + months, 12)
    y += start.year
    mo += 1
    day = min(start.day, [31, 29 if y % 4 == 0 and (y % 100 or y % 400 == 0) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][mo - 1])
    biz.paid_until = date(y, mo, day).isoformat()
    db.commit()
    return _row(db, biz, _today(c), owner_business_ids(db))


@router.post("/api/console/clients/{bid}/pause")
def pause(bid: int, c: Ctx = Depends(owner), db: Session = Depends(get_db)):
    biz = _client(db, bid, c)
    biz.status = "suspended"
    _log_all(db, biz, "account", "Account paused by the MejaPOS supplier")
    db.commit()
    return _row(db, biz, _today(c), owner_business_ids(db))


@router.post("/api/console/clients/{bid}/resume")
def resume(bid: int, c: Ctx = Depends(owner), db: Session = Depends(get_db)):
    biz = _client(db, bid, c)
    biz.status = "active"
    _log_all(db, biz, "account", "Account switched on again by the MejaPOS supplier")
    db.commit()
    return _row(db, biz, _today(c), owner_business_ids(db))


@router.post("/api/console/clients/{bid}/open")
def open_dashboard(bid: int, c: Ctx = Depends(dashboard_owner), db: Session = Depends(get_db)):
    """A 2-hour sign-in to the client's dashboard, in a separate tab, written to their Activity log."""
    biz = _client(db, bid, c)
    user = db.scalar(select(m.User).where(m.User.business_id == biz.id, m.User.active.is_(True)).order_by(m.User.id))
    if not user:
        raise HTTPException(409, "This client has no owner account")
    token = issue_token(db, "support", user_id=user.id, hours=2)
    _log_all(db, biz, "support", f"MejaPOS support ({c.who}) opened the dashboard to help")
    db.commit()
    return {"url": "/#support=" + token}


@router.post("/api/console/clients/{bid}/password")
def reset_password(bid: int, c: Ctx = Depends(dashboard_owner), db: Session = Depends(get_db)):
    biz = _client(db, bid, c)
    user = db.scalar(select(m.User).where(m.User.business_id == biz.id, m.User.active.is_(True)).order_by(m.User.id))
    if not user:
        raise HTTPException(409, "This client has no owner account")
    password = _temp_password()
    user.password_hash, user.must_change = hash_password(password), True
    for t in db.scalars(select(m.AuthToken).where(m.AuthToken.user_id == user.id, m.AuthToken.kind == "user")):
        db.delete(t)                                    # signed out everywhere
    _log_all(db, biz, "account", "Owner password reset by the MejaPOS supplier")
    db.commit()
    return {"email": user.email, "password": password}


@router.put("/api/console/settings")
def console_settings(body: dict = Body(...), c: Ctx = Depends(dashboard_owner), db: Session = Depends(get_db)):
    if "signup_open" in body:
        row = db.get(m.PlatformSetting, "signup_open") or m.PlatformSetting(key="signup_open")
        row.value = "1" if body["signup_open"] else "0"
        db.merge(row)
    db.commit()
    return {"signup_open": platform_setting(db, "signup_open") == "1"}
