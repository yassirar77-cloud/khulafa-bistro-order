"""Cloud dashboard API: sign-up / sign-in, set-up screens (menu, floor, kitchen, printers,
payments, e-mails, staff), reports."""
from __future__ import annotations

import io
import ipaddress
import os
import re
import secrets
from datetime import datetime, timedelta

from fastapi import APIRouter, Body, Depends, HTTPException, Request, Response
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import mailer, printing, reports
from . import models as m
from .database import get_db, now
from .orders import OPEN_STATES, order_json
from .security import (ALL_RIGHTS, DEFAULT_ROLES, PAUSED, RIGHTS, Ctx, audit, business_paused, check_password, client_ip, ctx,
                       hash_password, is_platform_owner, issue_token, limiter, owner_codes, pin_lookup, sha)

router = APIRouter()
EMAIL_RE = re.compile(r"^[^@\s]{1,64}@[^@\s]+\.[^@\s]{2,}$")
CODE_CHARS = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"
SETTING_KEYS = {
    "receipt_title": str, "receipt_header": str, "receipt_footer": str, "tax_reg_no": str,
    "service_charge_bp": int, "service_on_takeaway": bool, "tax_inclusive": bool, "rounding_5sen": bool,
    "default_tax_id": int, "default_station_id": int, "receipt_printer_id": int,
    "print_receipt_on_pay": bool, "print_bill_copies": int, "qr_ordering": bool, "qr_auto_accept": bool,
    "email_on_shift_close": bool, "require_cash_count": bool, "shift_times": str,
    "acc_cash_in_hand": str, "acc_cash_at_bank": str, "acc_sales": str, "acc_other_expense": str,
}
DEFAULT_SETTINGS = {"rounding_5sen": True, "print_receipt_on_pay": True, "qr_ordering": True, "qr_auto_accept": True,
                    "email_on_shift_close": True, "require_cash_count": True, "service_charge_bp": 0,
                    "shift_times": "07:00,19:00", "acc_cash_in_hand": "1-52000", "acc_cash_at_bank": "1-51000"}


# ------------------------------------------------------------ sign-up / sign-in

def _new_code(db: Session) -> str:
    while True:
        code = "".join(secrets.choice(CODE_CHARS) for _ in range(6))
        if not db.scalar(select(m.Outlet.id).where(m.Outlet.code == code)):
            return code


def _check_pin(pin: str) -> str:
    pin = str(pin or "").strip()
    if not re.fullmatch(r"\d{4,6}", pin):
        raise HTTPException(422, "PIN must be 4 to 6 digits")
    if len(set(pin)) == 1 or pin in ("1234", "12345", "123456"):
        raise HTTPException(422, "That PIN is too easy to guess. Choose another.")
    return pin


def seed_outlet(db: Session, business_id: int, name: str, manager_name: str, pin: str) -> m.Outlet:
    """A new restaurant starts with sensible basics so the till works on day one."""
    biz = db.get(m.Business, business_id)
    if biz and biz.max_outlets is not None:
        have = db.scalar(select(func.count(m.Outlet.id)).where(m.Outlet.business_id == business_id, m.Outlet.active.is_(True)))
        if have >= biz.max_outlets:
            raise HTTPException(409, f"Your plan allows {biz.max_outlets} shop(s). Contact your MejaPOS supplier to add more.")
    outlet = m.Outlet(business_id=business_id, name=name.strip()[:120], code=_new_code(db), settings=dict(DEFAULT_SETTINGS))
    db.add(outlet)
    db.flush()
    oid = outlet.id
    roles = {n: m.Role(outlet_id=oid, name=n, rights=r) for n, r in DEFAULT_ROLES.items()}
    db.add_all(roles.values())
    kitchen, drinks = m.Station(outlet_id=oid, name="Kitchen"), m.Station(outlet_id=oid, name="Drinks")
    hall = m.Section(outlet_id=oid, name="Main hall")
    db.add_all([kitchen, drinks, hall,
                m.Tax(outlet_id=oid, name="SST 6%", rate_bp=600),
                m.PaymentMethod(outlet_id=oid, name="Cash", kind="cash", sort=1),
                m.PaymentMethod(outlet_id=oid, name="QR Pay", kind="qr", sort=2),
                m.PaymentMethod(outlet_id=oid, name="Card", kind="card", sort=3),
                m.DeliveryPlatform(outlet_id=oid, name="GrabFood"), m.DeliveryPlatform(outlet_id=oid, name="foodpanda"),
                m.DeliveryPlatform(outlet_id=oid, name="ShopeeFood")])
    db.flush()
    outlet.settings = {**outlet.settings, "default_station_id": kitchen.id}
    for n in range(1, 11):
        db.add(m.DiningTable(outlet_id=oid, section_id=hall.id, name=f"T{n}", qr_token=secrets.token_urlsafe(12)))
    db.add(m.Staff(outlet_id=oid, name=manager_name.strip()[:80] or "Manager", pin_hash=hash_password(pin),
                   pin_lookup=pin_lookup(oid, pin), role_id=roles["Manager"].id))
    return outlet


def platform_setting(db: Session, key: str, default: str = "") -> str:
    row = db.get(m.PlatformSetting, key)
    return row.value if row else default


def signup_open(db: Session) -> bool:
    """Until the MejaPOS owner is set (CLOUDPOS_OWNER_OUTLETS) anyone may sign up; after that only when the owner allows it."""
    return not owner_codes() or platform_setting(db, "signup_open") == "1"


@router.get("/api/auth/config")
def auth_config(db: Session = Depends(get_db)):
    return {"signup_open": signup_open(db) or bool(os.environ.get("CLOUDPOS_SIGNUP_CODE", "").strip())}


@router.post("/api/auth/password")
def change_password(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    if not c.user or c.token_kind != "user":
        raise HTTPException(403, "Sign in with your own e-mail and password to change it")
    user = db.get(m.User, c.user.id)
    if not check_password(str(body.get("old") or ""), user.password_hash):
        raise HTTPException(422, "The current password is not correct")
    new = str(body.get("new") or "")
    if len(new) < 8:
        raise HTTPException(422, "The new password must be at least 8 characters")
    if new == body.get("old"):
        raise HTTPException(422, "Choose a password different from the one you were given")
    user.password_hash, user.must_change = hash_password(new), False
    db.commit()
    return {"ok": True}


@router.post("/api/auth/signup")
def signup(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    if not limiter.check("signup:" + client_ip(request), 5, 3600):
        raise HTTPException(429, "Too many sign-ups from here. Try again later.")
    need = os.environ.get("CLOUDPOS_SIGNUP_CODE", "").strip()
    if need and not secrets.compare_digest(str(body.get("invite_code") or "").strip(), need):
        raise HTTPException(403, "Invite code is not correct. Ask your POS supplier.")
    if not need and not signup_open(db):
        raise HTTPException(403, "New restaurants are set up by your MejaPOS supplier. Please contact them for an account.")
    email = str(body.get("email") or "").strip().lower()
    password = str(body.get("password") or "")
    restaurant = str(body.get("restaurant") or "").strip()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid e-mail address")
    if len(password) < 8:
        raise HTTPException(422, "Password must be at least 8 characters")
    if not restaurant:
        raise HTTPException(422, "Enter the restaurant name")
    pin = _check_pin(body.get("pin"))
    if db.scalar(select(m.User.id).where(m.User.email == email)):
        raise HTTPException(409, "This e-mail already has an account. Sign in instead.")
    biz = m.Business(name=restaurant[:120])
    db.add(biz)
    db.flush()
    user = m.User(business_id=biz.id, email=email, name=str(body.get("name") or "").strip()[:120], password_hash=hash_password(password))
    db.add(user)
    outlet = seed_outlet(db, biz.id, restaurant, user.name or "Manager", pin)
    db.add(m.ReportEmail(outlet_id=outlet.id, email=email))
    db.flush()
    token = issue_token(db, "user", user_id=user.id, hours=24 * 14)
    db.commit()
    return {"token": token, "outlet_id": outlet.id, "outlet_code": outlet.code}


@router.post("/api/auth/login")
def login(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    email = str(body.get("email") or "").strip().lower()
    key = f"login:{email}:{client_ip(request)}"
    if limiter.count(key, 600) >= 8:
        raise HTTPException(429, "Too many wrong tries. Wait 10 minutes.")
    user = db.scalar(select(m.User).where(m.User.email == email))
    if not user or not user.active or not check_password(str(body.get("password") or ""), user.password_hash):
        limiter.check(key, 8, 600)
        raise HTTPException(401, "E-mail or password is not correct")
    if business_paused(db, user.business_id):
        raise HTTPException(403, PAUSED)
    limiter.reset(key)
    token = issue_token(db, "user", user_id=user.id, hours=24 * 14)
    db.commit()
    return {"token": token}


@router.post("/api/auth/logout")
def logout(request: Request, db: Session = Depends(get_db)):
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        row = db.scalar(select(m.AuthToken).where(m.AuthToken.token_hash == sha(auth[7:].strip())))
        if row:
            db.delete(row)
            db.commit()
    return {"ok": True}


@router.get("/api/me")
def me(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    outlets = []
    if c.user:
        outlets = [{"id": o.id, "name": o.name, "code": o.code} for o in db.scalars(
            select(m.Outlet).where(m.Outlet.business_id == c.user.business_id, m.Outlet.active.is_(True)).order_by(m.Outlet.id))]
    o = c.outlet
    return {"who": c.who, "kind": c.kind, "rights": sorted(c.rights), "outlets": outlets, "all_rights": RIGHTS,
            "outlet": {"id": o.id, "name": o.name, "code": o.code, "currency": o.currency, "address": o.address,
                       "phone": o.phone, "tz_offset_min": o.tz_offset_min, "menu_version": o.menu_version,
                       "api_key_hint": o.api_key_hint, "settings": {**DEFAULT_SETTINGS, **(o.settings or {})}},
            "email_set_up": bool(mailer.configured()),
            "platform": c.token_kind == "user" and is_platform_owner(db, c.user),
            "support": c.token_kind == "support",
            "must_change": bool(c.user and c.token_kind == "user" and c.user.must_change)}


@router.post("/api/admin/outlets")
def add_outlet(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    if not c.user:
        raise HTTPException(403, "Only the owner can add an outlet")
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(422, "Enter the outlet name")
    outlet = seed_outlet(db, c.user.business_id, name, c.who, _check_pin(body.get("pin")))
    db.commit()
    return {"id": outlet.id, "code": outlet.code}


@router.put("/api/admin/settings")
def save_settings(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("settings.edit")
    o = db.get(m.Outlet, c.outlet.id)
    for k in ("name", "address", "phone"):
        if k in body:
            v = str(body[k] or "").strip()
            if k == "name" and not v:
                raise HTTPException(422, "Outlet name cannot be empty")
            setattr(o, k, v[:500])
    s = dict(o.settings or {})
    for k, v in (body.get("settings") or {}).items():
        if k not in SETTING_KEYS:
            continue
        t = SETTING_KEYS[k]
        if k == "shift_times":
            v = str(v or "").strip().lower() or "off"           # empty box = no fixed shift times
            if v != "off":
                try:
                    v = ",".join(f"{x // 60:02d}:{x % 60:02d}" for x in reports.parse_times(v)) or "off"
                except ValueError:
                    raise HTTPException(422, "Shift times must look like 07:00,19:00 (up to 4 times), or leave it empty")
            s[k] = v
            continue
        if v in (None, ""):
            s.pop(k, None)
        elif t is bool:
            s[k] = bool(v)
        elif t is int:
            try:
                s[k] = int(v)
            except (TypeError, ValueError):
                raise HTTPException(422, f"{k} must be a number")
        else:
            s[k] = str(v)[:500]
    if not 0 <= int(s.get("service_charge_bp") or 0) <= 3000:
        raise HTTPException(422, "Service charge must be between 0 and 30 %")
    for key, model in (("default_tax_id", m.Tax), ("default_station_id", m.Station), ("receipt_printer_id", m.Printer)):
        if s.get(key) and not db.scalar(select(model.id).where(model.id == s[key], model.outlet_id == o.id)):
            raise HTTPException(422, f"{key}: not found")
    o.settings = s
    audit(db, c, o.id, "settings", "Settings changed")
    db.commit()
    return {"ok": True}


@router.post("/api/admin/api-key")
def rotate_api_key(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """The key voice / online ordering uses to send orders in. Shown once."""
    c.need("settings.edit")
    key = "mp_" + secrets.token_urlsafe(30)
    o = db.get(m.Outlet, c.outlet.id)
    o.api_key_hash, o.api_key_hint = sha(key), key[:7] + "..."
    audit(db, c, o.id, "api_key", "Order API key replaced")
    db.commit()
    return {"api_key": key}


# ------------------------------------------------------------ generic set-up tables

def _str(maxlen=120, required=True):
    def f(v, **_):
        v = str(v or "").strip()
        if required and not v:
            raise ValueError("cannot be empty")
        return v[:maxlen]
    return f


def _int(lo=0, hi=10 ** 9, nullable=False):
    def f(v, **_):
        if v in (None, "") and nullable:
            return None
        try:
            n = int(v)
        except (TypeError, ValueError):
            raise ValueError("must be a whole number")
        if not lo <= n <= hi:
            raise ValueError(f"must be between {lo} and {hi}")
        return n
    return f


def _bool(v, **_):
    return bool(v)


def _fk(model, nullable=True):
    def f(v, db, outlet_id):
        if v in (None, "", 0, "0"):
            if nullable:
                return None
            raise ValueError("is required")
        row = db.scalar(select(model).where(model.id == int(v), model.outlet_id == outlet_id))
        if not row:
            raise ValueError("not found")
        return row.id
    return f


def _enum(*choices):
    def f(v, **_):
        if v not in choices:
            raise ValueError("must be one of " + ", ".join(choices))
        return v
    return f


def _email(v, **_):
    v = str(v or "").strip().lower()
    if not EMAIL_RE.match(v):
        raise ValueError("is not a valid e-mail address")
    return v


def _host(v, **_):
    v = str(v or "").strip()
    if not v:
        return ""
    try:
        ipaddress.IPv4Address(v)
    except ValueError:
        raise ValueError("must be the printer's IP address, like 192.168.1.50")
    return v


def _mac(v, **_):
    v = str(v or "").strip().upper().replace("-", ":")
    if v and not re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", v):
        raise ValueError("must look like 00:11:22:AA:BB:CC")
    return v


def _ids(model):
    def f(v, db, outlet_id):
        ids = [int(x) for x in (v or [])]
        ok = {r for r in db.scalars(select(model.id).where(model.outlet_id == outlet_id, model.id.in_(ids)))} if ids else set()
        if set(ids) - ok:
            raise ValueError("contains something that does not exist")
        return ids
    return f


def _rights(v, **_):
    return sorted(set(v or []) & ALL_RIGHTS)


RESOURCES: dict[str, dict] = {
    "taxes": {"model": m.Tax, "right": "menu.edit", "menu": True,
              "fields": {"name": _str(60), "rate_bp": _int(0, 3000)}},
    "categories": {"model": m.Category, "right": "menu.edit", "menu": True, "order": "sort",
                   "fields": {"name": _str(80), "sort": _int(0, 9999), "station_id": _fk(m.Station)}},
    "items": {"model": m.Item, "right": "menu.edit", "menu": True, "order": "sort",
              "fields": {"name": _str(120), "category_id": _fk(m.Category), "price": _int(0, 10 ** 7),
                         "takeaway_price": _int(0, 10 ** 7, nullable=True), "station_id": _fk(m.Station), "tax_id": _fk(m.Tax),
                         "addon_group_ids": _ids(m.AddonGroup), "aliases": _str(500, required=False), "sort": _int(0, 99999),
                         "sold_out": _bool}},
    "addon-groups": {"model": m.AddonGroup, "right": "menu.edit", "menu": True,
                     "fields": {"name": _str(80), "min_select": _int(0, 20), "max_select": _int(0, 20)}},
    "addons": {"model": m.Addon, "right": "menu.edit", "menu": True,
               "fields": {"group_id": _fk(m.AddonGroup, nullable=False), "name": _str(80), "price": _int(0, 10 ** 6)}},
    "sections": {"model": m.Section, "right": "menu.edit", "order": "sort",
                 "fields": {"name": _str(60), "sort": _int(0, 999)}},
    "tables": {"model": m.DiningTable, "right": "menu.edit",
               "fields": {"name": _str(40), "section_id": _fk(m.Section), "seats": _int(1, 99)}},
    "stations": {"model": m.Station, "right": "settings.edit",
                 "fields": {"name": _str(60), "printer_id": _fk(m.Printer), "copies": _int(1, 3)}},
    "printers": {"model": m.Printer, "right": "settings.edit",
                 "fields": {"name": _str(60), "conn": _enum("lan", "bluetooth"), "host": _host, "port": _int(1, 65535),
                            "bt_mac": _mac, "paper_mm": _enum(58, 80), "cut": _bool, "beep": _bool, "device_id": _fk(m.BridgeDevice)}},
    "payment-methods": {"model": m.PaymentMethod, "right": "settings.edit", "order": "sort",
                        "fields": {"name": _str(60), "kind": _enum("cash", "qr", "card", "ewallet", "platform", "other"),
                                   "sort": _int(0, 99)}},
    "platforms": {"model": m.DeliveryPlatform, "right": "settings.edit",
                  "fields": {"name": _str(60), "commission_bp": _int(0, 9000)}},
    "payees": {"model": m.Payee, "right": "settings.edit", "order": "name",
               "fields": {"name": _str(120), "kind": _enum("purchase", "staff", "other"),
                          "account_code": _str(40, required=False), "account_name": _str(120, required=False)}},
    "report-emails": {"model": m.ReportEmail, "right": "settings.edit",
                      "fields": {"email": _email, "shift_close": _bool, "day_close": _bool}},
    "roles": {"model": m.Role, "right": "staff.edit", "fields": {"name": _str(60), "rights": _rights}},
}
UNIQUE_NAME = {"taxes", "categories", "items", "addon-groups", "sections", "tables", "stations", "printers",
               "payment-methods", "platforms", "roles", "payees"}
DEFAULTS = {"port": 9100, "paper_mm": 80, "cut": True, "seats": 4, "copies": 1, "conn": "lan", "kind": "cash",
            "shift_close": True, "day_close": True}


def _spec(name: str) -> dict:
    if name not in RESOURCES:
        raise HTTPException(404, "Unknown list")
    return RESOURCES[name]


def _row_json(spec: dict, row) -> dict:
    d = {"id": row.id, **{k: getattr(row, k) for k in spec["fields"]}}
    if isinstance(row, m.DiningTable):
        d["qr_token"] = row.qr_token
    if isinstance(row, m.Printer):
        d.update(last_ok_at=row.last_ok_at.isoformat() + "Z" if row.last_ok_at else None, last_error=row.last_error,
                 last_error_at=row.last_error_at.isoformat() + "Z" if row.last_error_at else None)
    return d


def _apply(spec: dict, name: str, row, body: dict, db: Session, outlet_id: int, creating: bool):
    for k, conv in spec["fields"].items():
        if k not in body:
            if creating and k in DEFAULTS:
                setattr(row, k, DEFAULTS[k])
            elif creating and conv in (_bool,):
                setattr(row, k, False)
            continue
        try:
            setattr(row, k, conv(body[k], db=db, outlet_id=outlet_id))
        except ValueError as e:
            raise HTTPException(422, f"{k.replace('_', ' ').capitalize()} {e}")
    model = spec["model"]
    if creating:
        for k, conv in spec["fields"].items():
            if getattr(row, k, None) is None and k == "name":
                raise HTTPException(422, "Name cannot be empty")
    if name in UNIQUE_NAME:
        q = select(model.id).where(model.outlet_id == outlet_id, func.lower(model.name) == (row.name or "").lower())
        if hasattr(model, "active"):
            q = q.where(model.active.is_(True))
        if row.id:
            q = q.where(model.id != row.id)
        if db.scalar(q):
            raise HTTPException(409, f'"{row.name}" already exists')
    if isinstance(row, m.Printer):
        if row.conn == "lan" and not row.host:
            raise HTTPException(422, "Enter the printer's IP address")
        if row.conn == "bluetooth" and not row.bt_mac:
            raise HTTPException(422, "Enter the printer's Bluetooth address")


@router.get("/api/admin/{name}")
def list_rows(name: str, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    spec = _spec(name)
    model = spec["model"]
    q = select(model).where(model.outlet_id == c.outlet.id)
    if hasattr(model, "active"):
        q = q.where(model.active.is_(True))
    order = getattr(model, spec.get("order", "id"))
    return [_row_json(spec, r) for r in db.scalars(q.order_by(order, model.id))]


@router.post("/api/admin/{name}")
def create_row(name: str, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    spec = _spec(name)
    c.need(spec["right"])
    row = spec["model"](outlet_id=c.outlet.id)
    if isinstance(row, m.DiningTable):
        row.qr_token = secrets.token_urlsafe(12)
    _apply(spec, name, row, body, db, c.outlet.id, True)
    db.add(row)
    _touch_menu(spec, c, db)
    db.commit()
    return _row_json(spec, row)


@router.put("/api/admin/{name}/{row_id}")
def update_row(name: str, row_id: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    spec = _spec(name)
    c.need(spec["right"])
    model = spec["model"]
    row = db.scalar(select(model).where(model.id == row_id, model.outlet_id == c.outlet.id))
    if not row:
        raise HTTPException(404, "Not found")
    if isinstance(row, m.Item) and "price" in body and int(body.get("price") or 0) != row.price:
        audit(db, c, c.outlet.id, "price", f"{row.name}: {printing.money(row.price)} -> {printing.money(int(body['price']))}")
    _apply(spec, name, row, body, db, c.outlet.id, False)
    _touch_menu(spec, c, db)
    db.commit()
    return _row_json(spec, row)


@router.delete("/api/admin/{name}/{row_id}")
def delete_row(name: str, row_id: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    spec = _spec(name)
    c.need(spec["right"])
    model = spec["model"]
    row = db.scalar(select(model).where(model.id == row_id, model.outlet_id == c.outlet.id))
    if not row:
        raise HTTPException(404, "Not found")
    oid = c.outlet.id
    if isinstance(row, m.DiningTable) and db.scalar(select(m.Order.id).where(m.Order.table_id == row.id, m.Order.status.in_(OPEN_STATES))):
        raise HTTPException(409, "This table has an open bill. Close the bill first.")
    if isinstance(row, m.Role) and db.scalar(select(m.Staff.id).where(m.Staff.role_id == row.id, m.Staff.active.is_(True))):
        raise HTTPException(409, "Staff still use this role. Change their role first.")
    if isinstance(row, m.PaymentMethod) and row.kind == "cash" and db.scalar(
            select(func.count(m.PaymentMethod.id)).where(m.PaymentMethod.outlet_id == oid, m.PaymentMethod.kind == "cash",
                                                         m.PaymentMethod.active.is_(True))) <= 1:
        raise HTTPException(409, "Keep at least one cash payment method")
    if isinstance(row, m.Printer):
        for st in db.scalars(select(m.Station).where(m.Station.outlet_id == oid, m.Station.printer_id == row.id)):
            st.printer_id = None
    if isinstance(row, m.Station):
        for cat in db.scalars(select(m.Category).where(m.Category.outlet_id == oid, m.Category.station_id == row.id)):
            cat.station_id = None
        for it in db.scalars(select(m.Item).where(m.Item.outlet_id == oid, m.Item.station_id == row.id)):
            it.station_id = None
    if isinstance(row, m.Section):
        for t in db.scalars(select(m.DiningTable).where(m.DiningTable.outlet_id == oid, m.DiningTable.section_id == row.id)):
            t.section_id = None
    if isinstance(row, m.AddonGroup):
        for a in db.scalars(select(m.Addon).where(m.Addon.group_id == row.id)):
            a.active = False
    if hasattr(row, "active"):
        row.active = False
    else:
        db.delete(row)
    _touch_menu(spec, c, db)
    db.commit()
    return {"ok": True}


def _touch_menu(spec: dict, c: Ctx, db: Session) -> None:
    if spec.get("menu"):
        o = db.get(m.Outlet, c.outlet.id)
        o.menu_version = (o.menu_version or 0) + 1


# ------------------------------------------------------------ staff

@router.get("/api/people/staff")
def staff_list(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("staff.edit")
    return [{"id": s.id, "name": s.name, "role_id": s.role_id, "role": s.role.name if s.role else ""}
            for s in db.scalars(select(m.Staff).where(m.Staff.outlet_id == c.outlet.id, m.Staff.active.is_(True)).order_by(m.Staff.name))]


def _set_pin(db: Session, staff: m.Staff, pin: str) -> None:
    pin = _check_pin(pin)
    look = pin_lookup(staff.outlet_id, pin)
    q = select(m.Staff.id).where(m.Staff.outlet_id == staff.outlet_id, m.Staff.pin_lookup == look, m.Staff.active.is_(True))
    if staff.id:
        q = q.where(m.Staff.id != staff.id)
    if db.scalar(q):
        raise HTTPException(409, "Another staff member already uses this PIN. Choose a different one.")
    staff.pin_hash, staff.pin_lookup = hash_password(pin), look


def _staff_role(db: Session, c: Ctx, role_id) -> int | None:
    if not role_id:
        return None
    try:
        rid = int(role_id)
    except (TypeError, ValueError):
        raise HTTPException(422, "Pick a role")
    role = db.scalar(select(m.Role).where(m.Role.id == rid, m.Role.outlet_id == c.outlet.id))
    if not role:   # the screen was showing another outlet: save nothing rather than put the person in the wrong shop
        raise HTTPException(409, f"This screen is out of date (the outlet is now {c.outlet.name}). Reload the page and try again.")
    return role.id


@router.post("/api/people/staff")
def staff_save(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("staff.edit")
    sid = body.get("id")
    if sid:
        staff = db.scalar(select(m.Staff).where(m.Staff.id == int(sid), m.Staff.outlet_id == c.outlet.id))
        if not staff:
            raise HTTPException(404, "Staff not found")
    else:
        staff = m.Staff(outlet_id=c.outlet.id, name="", pin_hash="", pin_lookup="")
        if not body.get("pin"):
            raise HTTPException(422, "Set a PIN for the new staff member")
    if "name" in body or not sid:
        staff.name = str(body.get("name") or "").strip()[:80]
        if not staff.name:
            raise HTTPException(422, "Enter the staff name")
    if "role_id" in body:
        staff.role_id = _staff_role(db, c, body["role_id"])
    if body.get("pin"):
        _set_pin(db, staff, body["pin"])
    db.add(staff)
    audit(db, c, c.outlet.id, "staff", f"Staff saved: {staff.name}")
    db.commit()
    return {"id": staff.id}


@router.delete("/api/people/staff/{sid}")
def staff_delete(sid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("staff.edit")
    staff = db.scalar(select(m.Staff).where(m.Staff.id == sid, m.Staff.outlet_id == c.outlet.id))
    if not staff:
        raise HTTPException(404, "Staff not found")
    if c.staff and c.staff.id == staff.id:
        raise HTTPException(409, "You cannot remove yourself")
    staff.active, staff.pin_lookup = False, ""
    for tok in db.scalars(select(m.AuthToken).where(m.AuthToken.staff_id == staff.id)):
        db.delete(tok)
    audit(db, c, c.outlet.id, "staff", f"Staff removed: {staff.name}")
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------ tablets + printers

def _online(d: m.BridgeDevice) -> bool:
    return bool(d.last_seen_at and d.last_seen_at > now() - timedelta(seconds=40))


@router.get("/api/devices")
def devices(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    return [{"id": d.id, "name": d.name, "paired": bool(d.token_hash), "online": _online(d), "app_version": d.app_version,
             "last_seen_at": d.last_seen_at.isoformat() + "Z" if d.last_seen_at else None}
            for d in db.scalars(select(m.BridgeDevice).where(m.BridgeDevice.outlet_id == c.outlet.id, m.BridgeDevice.active.is_(True)))]


PAIR_MINUTES = 60


@router.post("/api/devices")
def device_add(body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """Make a 6-digit pairing code (valid PAIR_MINUTES) to type into the MejaPOS app."""
    c.need("settings.edit")
    for _ in range(50):
        code = f"{secrets.randbelow(10 ** 6):06d}"
        if not db.scalar(select(m.BridgeDevice.id).where(m.BridgeDevice.pair_code_hash == sha("pair:" + code),
                                                         m.BridgeDevice.pair_expires_at > now())):
            break
    # A tablet still waiting to pair gets the new code instead of a second "New tablet" line.
    d = db.scalar(select(m.BridgeDevice).where(m.BridgeDevice.outlet_id == c.outlet.id, m.BridgeDevice.active.is_(True),
                                               m.BridgeDevice.token_hash == "").order_by(m.BridgeDevice.id.desc()))
    if not d:
        d = m.BridgeDevice(outlet_id=c.outlet.id, name=str(body.get("name") or "New tablet").strip()[:80])
        db.add(d)
    d.pair_code_hash, d.pair_expires_at = sha("pair:" + code), now() + timedelta(minutes=PAIR_MINUTES)
    db.commit()
    return {"id": d.id, "pair_code": code, "valid_minutes": PAIR_MINUTES}


@router.delete("/api/devices/{did}")
def device_remove(did: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("settings.edit")
    d = db.scalar(select(m.BridgeDevice).where(m.BridgeDevice.id == did, m.BridgeDevice.outlet_id == c.outlet.id))
    if not d:
        raise HTTPException(404, "Tablet not found")
    d.active, d.token_hash, d.pair_code_hash = False, "", ""
    for p in db.scalars(select(m.Printer).where(m.Printer.outlet_id == c.outlet.id, m.Printer.device_id == d.id)):
        p.device_id = None
    db.commit()
    return {"ok": True}


@router.post("/api/printers/{pid}/test")
def printer_test(pid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("settings.edit")
    p = db.scalar(select(m.Printer).where(m.Printer.id == pid, m.Printer.outlet_id == c.outlet.id, m.Printer.active.is_(True)))
    if not p:
        raise HTTPException(404, "Printer not found")
    stations = [s.name for s in db.scalars(select(m.Station).where(m.Station.outlet_id == c.outlet.id, m.Station.printer_id == p.id,
                                                                    m.Station.active.is_(True)))]
    job = printing.queue_job(db, c.outlet.id, p.id, "test", f"Test print {p.name}", printing.test_doc(c.outlet, p, stations))[0]
    db.commit()
    return {"job_id": job.id}


def job_json(j: m.PrintJob, printers: dict) -> dict:
    return {"id": j.id, "kind": j.kind, "title": j.title, "status": j.status, "error": j.error, "attempts": j.attempts,
            "printer": printers.get(j.printer_id, ""), "order_id": j.order_id,
            "created_at": j.created_at.isoformat() + "Z", "done_at": j.done_at.isoformat() + "Z" if j.done_at else None,
            "age_s": int((now() - j.created_at).total_seconds())}


@router.get("/api/print-jobs")
def print_jobs(problems: int = 0, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    printing.requeue_stale(db, c.outlet.id)
    db.commit()
    printers = {p.id: p.name for p in db.scalars(select(m.Printer).where(m.Printer.outlet_id == c.outlet.id))}
    q = select(m.PrintJob).where(m.PrintJob.outlet_id == c.outlet.id)
    if problems:
        late = now() - timedelta(seconds=30)
        q = q.where(m.PrintJob.created_at > now() - timedelta(hours=12),
                    (m.PrintJob.status.in_(("failed", "no_printer"))) |
                    ((m.PrintJob.status.in_(("queued", "sent"))) & (m.PrintJob.created_at < late)))
    return [job_json(j, printers) for j in db.scalars(q.order_by(m.PrintJob.id.desc()).limit(100))]


@router.post("/api/print-jobs/{jid}/{action}")
def print_job_action(jid: int, action: str, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    j = db.scalar(select(m.PrintJob).where(m.PrintJob.id == jid, m.PrintJob.outlet_id == c.outlet.id))
    if not j:
        raise HTTPException(404, "Print job not found")
    if action == "retry":
        if j.status == "no_printer" or not j.printer_id:
            raise HTTPException(409, "No printer is set for this ticket. Set the station's printer under Kitchen > Kitchen stations, then print the ticket again from the bill.")
        if j.status in ("failed", "queued", "sent"):
            j.status, j.error, j.attempts, j.done_at = "queued", "", 0, None
    elif action == "dismiss":
        if j.status in ("failed", "no_printer", "queued"):
            j.status, j.done_at = "dismissed", now()
            audit(db, c, c.outlet.id, "print_dismiss", j.title)
    else:
        raise HTTPException(404, "Unknown action")
    db.commit()
    return {"ok": True}


@router.get("/api/tables/{tid}/qr.svg")
def table_qr(tid: int, request: Request, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    import qrcode
    import qrcode.image.svg
    t = db.scalar(select(m.DiningTable).where(m.DiningTable.id == tid, m.DiningTable.outlet_id == c.outlet.id))
    if not t:
        raise HTTPException(404, "Table not found")
    base = (os.environ.get("CLOUDPOS_PUBLIC_URL", "") or os.environ.get("RENDER_EXTERNAL_URL", "")).rstrip("/") or str(request.base_url).rstrip("/")
    img = qrcode.make(f"{base}/q/{t.qr_token}", image_factory=qrcode.image.svg.SvgPathImage, box_size=12, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml")


# ------------------------------------------------------------ dashboard + reports

@router.get("/api/dashboard")
def dashboard(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    oid = c.outlet.id
    open_orders = list(db.scalars(select(m.Order).where(m.Order.outlet_id == oid, m.Order.status.in_(OPEN_STATES)).order_by(m.Order.opened_at)))
    waits = [int((now() - o.opened_at).total_seconds()) for o in open_orders]
    start, end = reports.local_day_bounds(c.outlet, None)
    out = {"open": [{**order_json(o, brief=True), "wait_s": w} for o, w in zip(open_orders, waits)],
           "billed_unpaid": sum(1 for o in open_orders if o.status == "billed"),
           "longest_wait_s": max(waits) if waits else 0, "average_wait_s": sum(waits) // len(waits) if waits else 0,
           "devices_online": sum(1 for d in db.scalars(select(m.BridgeDevice).where(m.BridgeDevice.outlet_id == oid, m.BridgeDevice.active.is_(True))) if _online(d)),
           "print_problems": len(print_jobs(problems=1, c=c, db=db)),
           "shift": None}
    sh = db.scalar(select(m.Shift).where(m.Shift.outlet_id == oid, m.Shift.closed_at.is_(None)))
    if sh:
        out["shift"] = {"number": sh.number, "opened_at": sh.opened_at.isoformat() + "Z", "opened_by": sh.opened_by}
    if "reports.view" in c.rights:
        f = reports.period_figures(db, c.outlet, start, end)
        out["today"] = {k: f[k] for k in ("bills", "total", "discount", "tax", "methods", "sources", "types", "categories")}
        out["today"]["top_items"] = f["items"][:8]
    count = lambda model: db.scalar(select(func.count()).select_from(model).where(model.outlet_id == oid, model.active.is_(True))) or 0  # noqa: E731
    out["setup"] = {"categories": count(m.Category), "items": count(m.Item), "tables": count(m.DiningTable),
                    "printers": count(m.Printer), "tablets": count(m.BridgeDevice), "staff": count(m.Staff)}
    return out


@router.get("/api/dashboard/sales")
def dashboard_sales(period: str = "today", date_from: str | None = None, date_to: str | None = None,
                    c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """Paid bills for one period, with the same-length period before it for comparison."""
    c.need("reports.view")
    off = timedelta(minutes=c.outlet.tz_offset_min or 0)
    today = (now() + off).replace(hour=0, minute=0, second=0, microsecond=0)
    day = timedelta(days=1)
    first = today.replace(day=1)
    if period == "today":
        a, b = today, today
    elif period == "yesterday":
        a, b = today - day, today - day
    elif period == "7d":
        a, b = today - 6 * day, today
    elif period == "month":
        a, b = first, today
    elif period == "last_month":
        b = first - day
        a = b.replace(day=1)
    elif period == "custom":
        a, b = _day(date_from, today), _day(date_to, today)
        if b < a or (b - a).days > 366:
            raise HTTPException(422, "Choose a period of up to one year")
    else:
        raise HTTPException(422, "Unknown period")
    days = (b - a).days + 1
    start, end = a - off, b - off + day
    f = reports.period_figures(db, c.outlet, start, end)
    prev = reports.period_figures(db, c.outlet, start - days * day, start)
    hours = [{"hour": h, "bills": 0, "amount": 0} for h in range(24)]
    for closed_at, total in db.execute(select(m.Order.closed_at, m.Order.total).where(
            m.Order.outlet_id == c.outlet.id, m.Order.status == "paid", m.Order.closed_at >= start, m.Order.closed_at < end)):
        row = hours[(closed_at + off).hour]
        row["bills"] += 1
        row["amount"] += total
    voided = db.scalar(select(func.count()).select_from(m.Order).where(
        m.Order.outlet_id == c.outlet.id, m.Order.status == "void", m.Order.closed_at >= start, m.Order.closed_at < end)) or 0
    return {"period": period, "date_from": a.strftime("%Y-%m-%d"), "date_to": b.strftime("%Y-%m-%d"), "days": days,
            "bills": f["bills"], "total": f["total"], "prev_total": prev["total"], "voided": voided,
            "average_bill": f["total"] // f["bills"] if f["bills"] else 0, "average_day": f["total"] // days,
            "service": f["service"], "tax": f["tax"], "discount": f["discount"], "before_tax": f["total"] - f["tax"],
            "hours": hours, "methods": f["methods"], "types": f["types"], "sources": f["sources"],
            "categories": f["categories"], "top_items": f["items"][:8]}


def _day(s: str | None, default: datetime) -> datetime:
    try:
        return datetime.strptime(s, "%Y-%m-%d") if s else default
    except ValueError:
        raise HTTPException(422, "Date must look like 2026-12-31")


@router.get("/api/reports/sales")
def sales(date_from: str | None = None, date_to: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    off = timedelta(minutes=c.outlet.tz_offset_min)
    today = (now() + off).replace(hour=0, minute=0, second=0, microsecond=0)
    a, b = _day(date_from, today), _day(date_to, today)
    if b < a or (b - a).days > 366:
        raise HTTPException(422, "Choose a period of up to one year")
    f = reports.period_figures(db, c.outlet, a - off, b - off + timedelta(days=1))
    days = []
    for n in range(min((b - a).days + 1, 62)):
        d = a + timedelta(days=n)
        df = reports.period_figures(db, c.outlet, d - off, d - off + timedelta(days=1))
        days.append({"day": d.strftime("%Y-%m-%d"), "bills": df["bills"], "total": df["total"]})
    return {**f, "date_from": a.strftime("%Y-%m-%d"), "date_to": b.strftime("%Y-%m-%d"), "days": days}


@router.get("/api/reports/monthly")
def monthly(month: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    off = timedelta(minutes=c.outlet.tz_offset_min)
    try:
        first = datetime.strptime(month + "-01", "%Y-%m-%d") if month else (now() + off).replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    except ValueError:
        raise HTTPException(422, "Month must look like 2026-12")
    nxt = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
    return sales(first.strftime("%Y-%m-%d"), (nxt - timedelta(days=1)).strftime("%Y-%m-%d"), c, db)


def _shift_json(sh: m.Shift, outlet: m.Outlet) -> dict:
    s = sh.summary or {}
    day, period = reports.shift_day(outlet, sh)
    return {"id": sh.id, "number": sh.number, "business_day": day, "period": period, "opened_at": printing.fmt_dt(outlet, sh.opened_at), "opened_by": sh.opened_by,
            "closed_at": printing.fmt_dt(outlet, sh.closed_at) if sh.closed_at else None, "closed_by": sh.closed_by,
            "total": s.get("total"), "bills": s.get("bills"), "difference": s.get("difference"), "day_closed": sh.day_closed}


@router.get("/api/reports/shifts")
def shifts(running: int = 0, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    q = select(m.Shift).where(m.Shift.outlet_id == c.outlet.id)
    q = q.where(m.Shift.closed_at.is_(None)) if running else q.where(m.Shift.closed_at.is_not(None))
    out = []
    for sh in db.scalars(q.order_by(m.Shift.id.desc()).limit(60)):
        row = _shift_json(sh, c.outlet)
        if running:
            live = reports.shift_summary(db, c.outlet, sh)
            row.update(total=live["total"], bills=live["bills"], expected_cash=live["expected_cash"], methods=live["methods"])
        mail = db.scalar(select(m.EmailLog).where(m.EmailLog.outlet_id == c.outlet.id, m.EmailLog.kind == "shift_close",
                                                  m.EmailLog.ref_id == sh.id).order_by(m.EmailLog.id.desc()))
        row["email"] = {"status": mail.status, "error": mail.error, "to": mail.to} if mail else None
        out.append(row)
    return out


@router.get("/api/reports/shifts/{sid}")
def shift_detail(sid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    sh = db.scalar(select(m.Shift).where(m.Shift.id == sid, m.Shift.outlet_id == c.outlet.id))
    if not sh:
        raise HTTPException(404, "Shift not found")
    s = sh.summary if sh.closed_at else reports.shift_summary(db, c.outlet, sh)
    title = reports.shift_title(s) if sh.closed_at else f"SHIFT {sh.number} (STILL OPEN)"
    return {"summary": s, "text": reports.summary_text(s, title)}


@router.post("/api/reports/shifts/{sid}/email")
def shift_email(sid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    sh = db.scalar(select(m.Shift).where(m.Shift.id == sid, m.Shift.outlet_id == c.outlet.id, m.Shift.closed_at.is_not(None)))
    if not sh:
        raise HTTPException(404, "Closed shift not found")
    log = reports.email_report(db, c.outlet, "shift_close", sh.id, sh.summary, reports.shift_title(sh.summary), background=False)
    return {"status": log.status, "error": log.error, "to": log.to}


@router.get("/api/reports/day-close")
def day_close_preview(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    todo = list(db.scalars(select(m.Shift).where(m.Shift.outlet_id == c.outlet.id, m.Shift.closed_at.is_not(None),
                                                 m.Shift.day_closed.is_(False)).order_by(m.Shift.id)))
    running = db.scalar(select(func.count(m.Shift.id)).where(m.Shift.outlet_id == c.outlet.id, m.Shift.closed_at.is_(None)))
    s = reports.merge([sh.summary for sh in todo])
    s.update(outlet=c.outlet.name, currency=c.outlet.currency)
    if reports.shift_times(c.outlet):
        running = 0
    return {"shifts": [_shift_json(sh, c.outlet) for sh in todo], "running_shifts": running, "summary": s,
            "text": reports.summary_text(s, "DAY CLOSE") if todo else ""}


@router.post("/api/reports/day-close")
def day_close(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("shift.manage")
    running = db.scalar(select(func.count(m.Shift.id)).where(m.Shift.outlet_id == c.outlet.id, m.Shift.closed_at.is_(None)))
    if running and not reports.shift_times(c.outlet):          # with fixed shift times the next shift is always open
        raise HTTPException(409, "A shift is still open. Close the shift first, then close the day.")
    todo = list(db.scalars(select(m.Shift).where(m.Shift.outlet_id == c.outlet.id, m.Shift.closed_at.is_not(None),
                                                 m.Shift.day_closed.is_(False)).order_by(m.Shift.id)))
    if not todo:
        raise HTTPException(409, "Nothing to close: no finished shift since the last day close.")
    s = reports.merge([sh.summary for sh in todo])
    s.update(outlet=c.outlet.name, currency=c.outlet.currency)
    for sh in todo:
        sh.day_closed = True
    audit(db, c, c.outlet.id, "day_close", f"Shifts {todo[0].number}-{todo[-1].number}", s.get("total", 0))
    db.commit()
    log = reports.email_report(db, c.outlet, "day_close", todo[-1].id, s, "DAY CLOSE")
    return {"summary": s, "text": reports.summary_text(s, "DAY CLOSE"), "email": log.status if log else None}


def _month(c: Ctx, month: str | None) -> str:
    month = month or (now() + timedelta(minutes=c.outlet.tz_offset_min)).strftime("%Y-%m")
    try:
        datetime.strptime(month + "-01", "%Y-%m-%d")
    except ValueError:
        raise HTTPException(422, "Month must look like 2026-12")
    return month


@router.get("/api/reports/month-report")
def month_report(month: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    r = reports.month_report(db, c.outlet, _month(c, month))
    return {"report": r, "text": reports.month_text(r)}


@router.post("/api/reports/month-report/email")
def month_report_email(month: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    log = reports.email_month(db, c.outlet, _month(c, month), background=False)
    return {"status": log.status, "error": log.error, "to": log.to}


@router.get("/api/reports/accounts")
def accounts(month: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    return reports.accounts_book(db, c.outlet, _month(c, month))


@router.get("/api/reports/accounts.xlsx")
def accounts_xlsx(month: str | None = None, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    month = _month(c, month)
    data = reports.accounts_xlsx(reports.accounts_book(db, c.outlet, month))
    return Response(data, media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                    headers={"Content-Disposition": f'attachment; filename="{c.outlet.code}-accounts-{month}.xlsx"'})


@router.get("/api/reports/email-log")
def email_log(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    return [{"id": e.id, "kind": e.kind, "to": e.to, "subject": e.subject, "status": e.status, "error": e.error,
             "at": printing.fmt_dt(c.outlet, e.at)}
            for e in db.scalars(select(m.EmailLog).where(m.EmailLog.outlet_id == c.outlet.id).order_by(m.EmailLog.id.desc()).limit(50))]


@router.get("/api/reports/audit")
def audit_log(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("reports.view")
    return [{"who": a.who, "action": a.action, "detail": a.detail, "amount": a.amount, "at": printing.fmt_dt(c.outlet, a.at)}
            for a in db.scalars(select(m.Audit).where(m.Audit.outlet_id == c.outlet.id).order_by(m.Audit.id.desc()).limit(200))]
