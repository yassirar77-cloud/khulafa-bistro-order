"""Till API: staff PIN sign-in, orders, kitchen tickets, bills, payment, shift open / close."""
from __future__ import annotations

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from . import orders as svc
from . import hearing, printing, reports
from .api_admin import DEFAULT_SETTINGS
from .database import get_db, now
from .security import PAUSED, Ctx, audit, business_paused, check_password, client_ip, ctx, issue_token, limiter, pin_lookup

router = APIRouter()


@router.post("/api/till/login")
def till_login(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    code = str(body.get("outlet_code") or "").strip().upper()
    pin = str(body.get("pin") or "").strip()
    key = f"pin:{code}:{client_ip(request)}"
    if limiter.count(key, 300) >= 8:
        raise HTTPException(429, "Too many wrong PINs. Wait 5 minutes or ask the manager.")
    outlet = db.scalar(select(m.Outlet).where(m.Outlet.code == code, m.Outlet.active.is_(True)))
    staff = None
    if outlet and pin:
        staff = db.scalar(select(m.Staff).where(m.Staff.outlet_id == outlet.id, m.Staff.active.is_(True),
                                                m.Staff.pin_lookup == pin_lookup(outlet.id, pin)))
        if staff and not check_password(pin, staff.pin_hash):
            staff = None
    if not staff:
        limiter.check(key, 8, 300)
        raise HTTPException(401, "Outlet code or PIN is not correct")
    limiter.reset(key)
    if business_paused(db, outlet.business_id):
        raise HTTPException(403, PAUSED)
    token = issue_token(db, "staff", staff_id=staff.id, outlet_id=outlet.id, hours=16)
    db.commit()
    return {"token": token, "name": staff.name, "outlet": outlet.name}


@router.get("/api/till/bootstrap")
def bootstrap(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    oid, o = c.outlet.id, c.outlet

    def rows(model, order=None):
        q = select(model).where(model.outlet_id == oid)
        if hasattr(model, "active"):
            q = q.where(model.active.is_(True))
        return list(db.scalars(q.order_by(order if order is not None else model.id)))
    sh = svc.open_shift(db, oid)
    return {
        "who": c.who, "rights": sorted(c.rights),
        "outlet": {"id": o.id, "name": o.name, "currency": o.currency, "menu_version": o.menu_version,
                   "settings": {**DEFAULT_SETTINGS, **(o.settings or {})}},
        "categories": [{"id": x.id, "name": x.name} for x in rows(m.Category, m.Category.sort)],
        "items": [{"id": x.id, "name": x.name, "category_id": x.category_id, "price": x.price, "takeaway_price": x.takeaway_price,
                   "addon_group_ids": x.addon_group_ids or [], "sold_out": x.sold_out} for x in rows(m.Item, m.Item.sort)],
        "addon_groups": [{"id": g.id, "name": g.name, "min_select": g.min_select, "max_select": g.max_select} for g in rows(m.AddonGroup)],
        "addons": [{"id": a.id, "group_id": a.group_id, "name": a.name, "price": a.price} for a in rows(m.Addon)],
        "sections": [{"id": s.id, "name": s.name} for s in rows(m.Section, m.Section.sort)],
        "tables": [{"id": t.id, "name": t.name, "section_id": t.section_id, "seats": t.seats} for t in rows(m.DiningTable)],
        "payment_methods": [{"id": p.id, "name": p.name, "kind": p.kind} for p in rows(m.PaymentMethod, m.PaymentMethod.sort)],
        "platforms": [{"id": p.id, "name": p.name} for p in rows(m.DeliveryPlatform)],
        "payees": [{"name": p.name, "kind": p.kind} for p in rows(m.Payee, m.Payee.name)],
        "shift": _shift_now(o, sh) if sh else None,
        "notes": reports.NOTES,
    }


def _shift_now(o: m.Outlet, sh: m.Shift) -> dict:
    sl = reports.slot(o, sh.opened_at)
    return {"id": sh.id, "number": sh.number, "opened_by": sh.opened_by, "opened_at": sh.opened_at.isoformat() + "Z",
            "period": sl["period"], "business_day": sl["business_day"],
            "due_at": sl["due_at"].isoformat() + "Z" if sl["due_at"] else None}


@router.get("/api/till/orders")
def list_orders(status: str = "open", c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    q = select(m.Order).where(m.Order.outlet_id == c.outlet.id)
    if status == "open":
        q = q.where(m.Order.status.in_(svc.OPEN_STATES)).order_by(m.Order.opened_at)
    else:
        q = q.where(m.Order.status.in_(("paid", "void"))).order_by(m.Order.closed_at.desc()).limit(60)
    return [{**svc.order_json(o, brief=True), "wait_s": int((now() - o.opened_at).total_seconds())} for o in db.scalars(q)]


@router.post("/api/till/orders")
def create_order(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.open_order(db, c.outlet, order_type=str(body.get("order_type") or "dine_in"), table_id=body.get("table_id"),
                           label=str(body.get("label") or ""), platform_id=body.get("platform_id"), waiter=c.who)
    db.commit()
    return svc.order_json(order)


@router.get("/api/till/orders/{oid}")
def read_order(oid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    return svc.order_json(svc.get_order(db, c.outlet.id, oid))


@router.post("/api/till/hear")
def hear(request: Request, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """What a waiter said, as lines to show them. Adds nothing: the till asks first."""
    c.need("till.sell")
    if not limiter.check(f"hear:{c.outlet.id}:{client_ip(request)}", 60, 60):
        raise HTTPException(429, "Too many tries. Wait a minute.")
    said = [body.get("text")] + [a for a in (body.get("alternatives") or []) if isinstance(a, str)]
    items = db.scalars(select(m.Item).where(m.Item.outlet_id == c.outlet.id, m.Item.active.is_(True))).all()
    return hearing.hear([s for s in said if s], items)


@router.post("/api/till/orders/{oid}/items")
def add_items(oid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.add_lines(db, c.outlet, order, body.get("lines") or [], by=c.who)
    if body.get("send"):
        svc.send_to_kitchen(db, c.outlet, order, by=c.who)
    db.commit()
    return svc.order_json(order)


def _item(order: m.Order, iid: int) -> m.OrderItem:
    it = next((i for i in order.items if i.id == iid), None)
    if not it:
        raise HTTPException(404, "Item not found on this bill")
    return it


@router.put("/api/till/orders/{oid}/items/{iid}")
def edit_item(oid: int, iid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    it = _item(order, iid)
    if it.status != "new":
        raise HTTPException(409, "This item was already sent to the kitchen. Cancel it and add it again to change it.")
    if "qty" in body:
        qty = int(body["qty"])
        if not 1 <= qty <= 99:
            raise HTTPException(422, "Quantity must be 1 to 99")
        it.qty = qty
    if "note" in body:
        it.note = str(body["note"] or "").strip()[:200]
    svc.recalc(order, c.outlet)
    db.commit()
    return svc.order_json(order)


@router.post("/api/till/orders/{oid}/items/{iid}/void")
def void_item(oid: int, iid: int, body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    it = _item(order, iid)
    if it.status in ("new", "held"):
        c.need("till.sell")
        order.items.remove(it)                    # never reached the kitchen: simply take it off
        db.flush()
        svc.recalc(order, c.outlet)
    else:
        c.need("till.void")
        reason = str(body.get("reason") or "").strip()
        if len(reason) < 3:
            raise HTTPException(422, "Give a reason for cancelling an item the kitchen already has")
        svc.void_item(db, c.outlet, order, it, by=c.who, reason=reason)
        audit(db, c, c.outlet.id, "void_item", f"Bill {order.number} {order.label}: {it.qty} x {it.name} ({reason})", it.line_total)
    db.commit()
    return svc.order_json(order)


@router.post("/api/till/orders/{oid}/send")
def send(oid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    kots = svc.send_to_kitchen(db, c.outlet, order, by=c.who)
    db.commit()
    return {**svc.order_json(order), "sent_kots": len(kots)}


@router.post("/api/till/orders/{oid}/accept")
def accept_held(oid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    """QR items waiting for staff to accept them (when 'accept QR orders automatically' is off)."""
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    svc.send_to_kitchen(db, c.outlet, order, by=c.who, source="qr", from_status="held")
    db.commit()
    return svc.order_json(order)


@router.post("/api/till/orders/{oid}/discount")
def discount(oid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.discount")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    kind = str(body.get("kind") or "")
    if kind not in ("", "amount", "percent"):
        raise HTTPException(422, "Discount must be an amount or a percent")
    try:
        value = int(body.get("value") or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, "Discount is not a number")
    if value < 0 or (kind == "percent" and value > 10000):
        raise HTTPException(422, "Discount is out of range")
    order.discount_kind, order.discount_value, order.discount_by = (kind if value else ""), value, c.who
    svc.recalc(order, c.outlet)
    if order.status == "billed":
        order.status = "open"
    audit(db, c, c.outlet.id, "discount", f"Bill {order.number} {order.label}", order.discount)
    db.commit()
    return svc.order_json(order)


@router.post("/api/till/orders/{oid}/move")
def move(oid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    svc.lock_outlet(db, c.outlet)
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    t = db.scalar(select(m.DiningTable).where(m.DiningTable.id == int(body.get("table_id") or 0), m.DiningTable.outlet_id == c.outlet.id,
                                               m.DiningTable.active.is_(True)))
    if not t:
        raise HTTPException(404, "Table not found")
    if db.scalar(select(m.Order.id).where(m.Order.outlet_id == c.outlet.id, m.Order.table_id == t.id, m.Order.status.in_(svc.OPEN_STATES),
                                           m.Order.id != order.id)):
        raise HTTPException(409, f"{t.name} already has an open bill")
    audit(db, c, c.outlet.id, "move", f"Bill {order.number}: {order.label} -> {t.name}")
    order.table_id, order.label, order.order_type = t.id, t.name, "dine_in"
    svc.recalc(order, c.outlet)
    db.commit()
    return svc.order_json(order)


def _receipt_printer(outlet: m.Outlet) -> int | None:
    return (outlet.settings or {}).get("receipt_printer_id")


@router.post("/api/till/orders/{oid}/bill")
def print_bill(oid: int, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    svc.send_to_kitchen(db, c.outlet, order, by=c.who)
    svc.recalc(order, c.outlet)
    again = order.status == "billed"
    if again:
        c.need("till.reprint")
        audit(db, c, c.outlet.id, "reprint", f"Bill {order.number} {order.label}")
    order.status = "billed"
    printing.queue_job(db, c.outlet.id, _receipt_printer(c.outlet), "bill", f"Bill #{order.number} {order.label}",
                       printing.bill_doc(c.outlet, order, reprint=again), order.id,
                       int((c.outlet.settings or {}).get("print_bill_copies") or 1))
    db.commit()
    return {**svc.order_json(order), "preview": printing.to_text(printing.bill_doc(c.outlet, order))}


@router.post("/api/till/orders/{oid}/pay")
def pay(oid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.sell")
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.pay(db, c.outlet, order, body.get("payments") or [], by=c.who)
    want = body.get("print_receipt")
    if want if want is not None else (c.outlet.settings or {}).get("print_receipt_on_pay", True):
        printing.queue_job(db, c.outlet.id, _receipt_printer(c.outlet), "receipt", f"Receipt #{order.number} {order.label}",
                           printing.bill_doc(c.outlet, order, receipt=True), order.id)
    db.commit()
    return {**svc.order_json(order), "change": sum(p.change for p in order.payments),
            "preview": printing.to_text(printing.bill_doc(c.outlet, order, receipt=True))}


@router.post("/api/till/orders/{oid}/void")
def void_order(oid: int, body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    order = svc.get_order(db, c.outlet.id, oid, lock=True)
    svc.need_open(order)
    sent = any(i.status == "sent" for i in order.items)
    c.need("till.void" if sent else "till.sell")
    reason = str(body.get("reason") or "").strip()
    if sent and len(reason) < 3:
        raise HTTPException(422, "Give a reason for cancelling this bill")
    amount = order.total
    svc.void_order(db, c.outlet, order, by=c.who, reason=reason or "Empty bill")
    if sent:
        audit(db, c, c.outlet.id, "void_bill", f"Bill {order.number} {order.label} ({reason})", amount)
    db.commit()
    return svc.order_json(order)


@router.post("/api/till/orders/{oid}/reprint")
def reprint(oid: int, body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("till.reprint")
    order = svc.get_order(db, c.outlet.id, oid)
    what = str(body.get("what") or "")
    if what == "kot":
        kots = list(db.scalars(select(m.Kot).where(m.Kot.order_id == order.id, m.Kot.outlet_id == c.outlet.id).order_by(m.Kot.id)))
        n = 0
        for kot in kots:
            items = [i for i in order.items if i.kot_id == kot.id and i.status == "sent"]
            if not items:
                continue
            st = db.get(m.Station, kot.station_id) if kot.station_id else None
            printing.queue_job(db, c.outlet.id, st.printer_id if st else None, "kot", f"REPRINT KOT #{kot.number} {order.label}",
                               printing.kot_doc(c.outlet, order, kot, items, reprint=True), order.id)
            n += 1
        if not n:
            raise HTTPException(409, "Nothing on this bill has been sent to the kitchen")
    elif what in ("bill", "receipt"):
        if what == "receipt" and order.status != "paid":
            raise HTTPException(409, "This bill is not paid yet")
        printing.queue_job(db, c.outlet.id, _receipt_printer(c.outlet), what, f"REPRINT {what} #{order.number} {order.label}",
                           printing.bill_doc(c.outlet, order, receipt=what == "receipt", reprint=True), order.id)
    else:
        raise HTTPException(422, "Choose what to print again")
    audit(db, c, c.outlet.id, "reprint", f"{what} bill {order.number} {order.label}")
    db.commit()
    return {"ok": True}


# ------------------------------------------------------------ shift

@router.post("/api/till/shift/open")
def shift_open(body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("shift.manage")
    svc.lock_outlet(db, c.outlet)
    if svc.open_shift(db, c.outlet.id):
        raise HTTPException(409, "A shift is already open")
    try:
        opening = int(body.get("opening_float") or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, "Opening cash is not a number")
    if opening < 0:
        raise HTTPException(422, "Opening cash cannot be negative")
    sh = m.Shift(outlet_id=c.outlet.id, number=svc.next_seq(db, c.outlet, "shift_seq"), opened_by=c.who, opening_float=opening)
    db.add(sh)
    audit(db, c, c.outlet.id, "shift_open", f"Shift {sh.number}", opening)
    db.commit()
    return {"id": sh.id, "number": sh.number}


@router.post("/api/till/shift/cash")
def shift_cash(body: dict = Body(...), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("shift.manage")
    sh = svc.open_shift(db, c.outlet.id)
    if not sh:
        raise HTTPException(409, "No shift is open")
    kind, reason = str(body.get("kind") or ""), str(body.get("reason") or "").strip()
    try:
        amount = int(body.get("amount") or 0)
    except (TypeError, ValueError):
        raise HTTPException(422, "Amount is not a number")
    category = str(body.get("category") or "other")
    if kind not in ("in", "out", "bank") or amount <= 0:
        raise HTTPException(422, "Enter cash in, cash out or an online payment, with an amount")
    if category not in reports.EXPENSE_TYPES:
        raise HTTPException(422, "Choose what kind of expense it is")
    if len(reason) < 3:
        raise HTTPException(422, "Write who was paid and what for")
    db.add(m.CashMove(outlet_id=c.outlet.id, shift_id=sh.id, kind=kind, amount=amount, reason=reason[:200], by=c.who,
                      category="" if kind == "in" else category))
    audit(db, c, c.outlet.id, "paid_online" if kind == "bank" else "cash_" + kind, reason, amount)
    db.commit()
    return {"ok": True}


@router.get("/api/till/shift")
def shift_now(c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    sh = svc.open_shift(db, c.outlet.id)
    if not sh:
        return {"shift": None}
    s = reports.shift_summary(db, c.outlet, sh)
    if "shift.manage" not in c.rights and "reports.view" not in c.rights:
        s = {k: s[k] for k in ("shift_number", "opened_at", "opened_by", "pending_bills")}
    return {"shift": s}


@router.post("/api/till/shift/close")
def shift_close(body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    c.need("shift.manage")
    svc.lock_outlet(db, c.outlet)
    sh = svc.open_shift(db, c.outlet.id)
    if not sh:
        raise HTTPException(409, "No shift is open")
    den_in = body.get("denominations") or {}
    den, counted = {}, 0
    try:
        for note in reports.NOTES:
            n = int(den_in.get(str(note), 0) or 0)
            if n < 0:
                raise ValueError
            den[str(note)] = n
            counted += note * n
        coins = int(den_in.get("coins", 0) or 0)
        closing_float = int(body.get("closing_float") or 0)
        if coins < 0 or closing_float < 0:
            raise ValueError
        den["coins"] = coins
        counted += coins
        if body.get("counted_cash") not in (None, ""):
            counted = int(body["counted_cash"])
            den = {}
    except (TypeError, ValueError):
        raise HTTPException(422, "Cash count is not valid")
    if (c.outlet.settings or {}).get("require_cash_count", True) and not den_in and body.get("counted_cash") in (None, ""):
        raise HTTPException(422, "Count the cash in the drawer first")
    sh.counted_cash, sh.denominations, sh.closing_float = counted, den, closing_float
    sh.closed_at, sh.closed_by = now(), c.who
    db.flush()
    sh.summary = reports.shift_summary(db, c.outlet, sh)
    audit(db, c, c.outlet.id, "shift_close", f"Shift {sh.number}: cash {'over' if (sh.summary['difference'] or 0) >= 0 else 'short'} "
          f"{printing.money(abs(sh.summary['difference'] or 0))}", sh.summary["total"])
    # With fixed shift times (07:00 / 19:00) the shop never stops: the next shift opens by itself with the cash left in the drawer.
    nxt = None
    if reports.shift_times(c.outlet) and body.get("open_next", True):
        nxt = m.Shift(outlet_id=c.outlet.id, number=svc.next_seq(db, c.outlet, "shift_seq"), opened_by=c.who, opening_float=closing_float)
        db.add(nxt)
        audit(db, c, c.outlet.id, "shift_open", f"Shift {nxt.number} (opened by closing shift {sh.number})", closing_float)
    db.commit()
    title = reports.shift_title(sh.summary)
    text = reports.summary_text(sh.summary, title)
    if body.get("print", True) and _receipt_printer(c.outlet):
        short = text.split("\n\n")[0]                       # the money part; the item list goes by e-mail
        printing.queue_job(db, c.outlet.id, _receipt_printer(c.outlet), "report", title, [{"t": ln} for ln in short.split("\n")])
        db.commit()
    email = None
    if (c.outlet.settings or {}).get("email_on_shift_close", True):
        log = reports.email_report(db, c.outlet, "shift_close", sh.id, sh.summary, title)
        email = {"status": log.status, "to": log.to, "error": log.error}
        # last shift of the month closed -> the monthly report goes out too (once)
        month = sh.summary["business_day"][:7]
        if reports.slot(c.outlet, now())["business_day"][:7] != month and not db.scalar(select(m.EmailLog.id).where(
                m.EmailLog.outlet_id == c.outlet.id, m.EmailLog.kind == "month", m.EmailLog.ref_id == int(month.replace("-", "")))):
            reports.email_month(db, c.outlet, month)
    return {"summary": sh.summary, "text": text, "email": email,
            "next_shift": {"number": nxt.number, "period": reports.slot(c.outlet, nxt.opened_at)["period"]} if nxt else None}
