"""Passwords, PINs, sign-in tokens and who-may-do-what."""
from __future__ import annotations

import hashlib
import hmac
import os
import secrets
import time
from dataclasses import dataclass, field
from datetime import timedelta

from fastapi import Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .database import get_db, now

RIGHTS = {
    "till.sell": "Take orders and payments",
    "till.discount": "Give a discount",
    "till.void": "Remove an item already sent to the kitchen / cancel a bill",
    "till.reprint": "Print a bill or kitchen ticket again",
    "shift.manage": "Open and close the shift, cash in / out",
    "reports.view": "See sales reports",
    "menu.edit": "Change menu, prices, tables",
    "settings.edit": "Change printers, payment methods, e-mails",
    "staff.edit": "Add staff, change roles and PINs",
}
ALL_RIGHTS = set(RIGHTS)
DEFAULT_ROLES = {
    "Manager": sorted(ALL_RIGHTS),
    "Cashier": ["till.sell", "till.discount", "till.reprint", "shift.manage"],
    "Waiter": ["till.sell"],
}


def secret() -> bytes:
    return (os.environ.get("CLOUDPOS_SECRET") or "dev-only-secret-set-CLOUDPOS_SECRET").encode()


def sha(text: str) -> str:
    return hashlib.sha256(text.encode()).hexdigest()


def hash_password(pw: str) -> str:
    salt = secrets.token_bytes(16)
    dk = hashlib.pbkdf2_hmac("sha256", pw.encode(), salt, 200_000)
    return f"pbkdf2${salt.hex()}${dk.hex()}"


def check_password(pw: str, stored: str) -> bool:
    try:
        _, salt, dk = stored.split("$")
        got = hashlib.pbkdf2_hmac("sha256", pw.encode(), bytes.fromhex(salt), 200_000)
        return hmac.compare_digest(got.hex(), dk)
    except Exception:
        return False


def pin_lookup(outlet_id: int, pin: str) -> str:
    return hmac.new(secret(), f"{outlet_id}:{pin}".encode(), hashlib.sha256).hexdigest()


def new_token() -> str:
    return secrets.token_urlsafe(32)


# ------------------------------------------------------------ attempt limiter

class Limiter:
    """Small in-memory limiter: at most `limit` hits per `window` seconds for a key."""

    def __init__(self):
        self.hits: dict[str, list[float]] = {}

    def check(self, key: str, limit: int, window: int) -> bool:
        t = time.time()
        arr = [x for x in self.hits.get(key, []) if t - x < window]
        ok = len(arr) < limit
        if ok:
            arr.append(t)
        self.hits[key] = arr
        if len(self.hits) > 20000:
            self.hits.clear()
        return ok

    def count(self, key: str, window: int) -> int:
        t = time.time()
        return len([x for x in self.hits.get(key, []) if t - x < window])

    def reset(self, key: str):
        self.hits.pop(key, None)


limiter = Limiter()


def client_ip(request: Request) -> str:
    fwd = request.headers.get("x-forwarded-for", "")
    return (fwd.split(",")[0].strip() if fwd else "") or (request.client.host if request.client else "?")


# ------------------------------------------------------------ the MejaPOS owner and paused clients

PAUSED = "This MejaPOS account is paused. Please contact your MejaPOS supplier."


def owner_codes() -> set[str]:
    """Outlet codes of the MejaPOS owner's own shops (env CLOUDPOS_OWNER_OUTLETS, e.g. "VTMZ77"):
    whoever owns the business with those outlets runs the Owner console."""
    return {c.strip().upper() for c in os.environ.get("CLOUDPOS_OWNER_OUTLETS", "").split(",") if c.strip()}


def owner_business_ids(db: Session) -> set[int]:
    codes = owner_codes()
    if not codes:
        return set()
    return set(db.scalars(select(m.Outlet.business_id).where(m.Outlet.code.in_(codes))))


def is_platform_owner(db: Session, user: m.User | None) -> bool:
    return bool(user and user.active and user.business_id in owner_business_ids(db))


def business_paused(db: Session, business_id: int) -> bool:
    biz = db.get(m.Business, business_id)
    return bool(biz and biz.status == "suspended")


# ------------------------------------------------------------ who is calling

@dataclass
class Ctx:
    outlet: m.Outlet
    who: str
    kind: str                       # user | staff
    rights: set = field(default_factory=set)
    user: m.User | None = None
    staff: m.Staff | None = None
    token_kind: str = ""            # user | staff | claude | support

    def need(self, right: str):
        if right not in self.rights:
            raise HTTPException(403, f"Not allowed: {RIGHTS.get(right, right)}. Ask a manager.")


def issue_token(db: Session, kind: str, *, user_id=None, staff_id=None, outlet_id=None, hours=12) -> str:
    tok = new_token()
    db.add(m.AuthToken(token_hash=sha(tok), kind=kind, user_id=user_id, staff_id=staff_id,
                       outlet_id=outlet_id, expires_at=now() + timedelta(hours=hours)))
    return tok


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Please sign in")
    return authorization[7:].strip()


def ctx(authorization: str | None = Header(None), x_outlet: str | None = Header(None),
        db: Session = Depends(get_db)) -> Ctx:
    row = db.scalar(select(m.AuthToken).where(m.AuthToken.token_hash == sha(_bearer(authorization))))
    if not row or row.expires_at < now():
        raise HTTPException(401, "Please sign in again")
    if row.kind == "staff":
        staff = db.get(m.Staff, row.staff_id)
        outlet = db.get(m.Outlet, row.outlet_id)
        if not staff or not staff.active or not outlet or not outlet.active:
            raise HTTPException(401, "Please sign in again")
        if business_paused(db, outlet.business_id):
            raise HTTPException(403, PAUSED)
        rights = set(staff.role.rights) & ALL_RIGHTS if staff.role else set()
        return Ctx(outlet=outlet, who=staff.name, kind="staff", rights=rights, staff=staff, token_kind="staff")
    user = db.get(m.User, row.user_id)
    if not user or not user.active:
        raise HTTPException(401, "Please sign in again")
    q = select(m.Outlet).where(m.Outlet.business_id == user.business_id, m.Outlet.active.is_(True))
    if x_outlet and x_outlet.isdigit():
        q = q.where(m.Outlet.id == int(x_outlet))
    outlet = db.scalars(q.order_by(m.Outlet.id)).first()
    if not outlet:
        raise HTTPException(404, "Outlet not found")
    if row.kind == "support":          # the MejaPOS owner helping this client: may come in even when paused
        who = "MejaPOS support"
    else:
        if business_paused(db, user.business_id):
            raise HTTPException(403, PAUSED)
        who = (user.name or user.email) + (" (Claude)" if row.kind == "claude" else "")   # Claude-made changes show in the audit log
    return Ctx(outlet=outlet, who=who, kind="user", rights=set(ALL_RIGHTS), user=user, token_kind=row.kind)


def audit(db: Session, c: Ctx | None, outlet_id: int, action: str, detail: str = "", amount: int = 0, who: str = ""):
    db.add(m.Audit(outlet_id=outlet_id, who=(c.who if c else who)[:80], action=action, detail=detail[:400], amount=amount))
