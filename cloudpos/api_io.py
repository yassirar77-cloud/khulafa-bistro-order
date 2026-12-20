"""Doors to the outside: the printing tablets, the customer QR page, and the order API
that voice ordering (or any other system) uses to send orders in."""
from __future__ import annotations

from datetime import timedelta

from fastapi import APIRouter, Body, Depends, Header, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from . import models as m
from . import orders as svc
from . import printing
from .database import get_db, now
from .security import PAUSED, business_paused, client_ip, limiter, new_token, sha

router = APIRouter()
KOT_MAX_AGE_MIN = 20       # an older kitchen ticket is not printed any more (staff were warned on screen long before)


# ------------------------------------------------------------ printing tablets

@router.post("/api/bridge/pair")
def bridge_pair(request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    if not limiter.check("pair:" + client_ip(request), 10, 600):
        raise HTTPException(429, "Too many tries. Wait 10 minutes.")
    code = "".join(ch for ch in str(body.get("code") or "") if ch.isdigit())
    d = db.scalar(select(m.BridgeDevice).where(m.BridgeDevice.pair_code_hash == sha("pair:" + code), m.BridgeDevice.active.is_(True),
                                                m.BridgeDevice.pair_expires_at > now())) if len(code) == 6 else None
    if not d:
        raise HTTPException(404, "This pairing code is wrong or old. On the dashboard open Settings > Printer settings, press Pair a tablet and type the NEW 6-digit code shown there (each new code replaces the one before).")
    token = new_token()
    d.token_hash, d.pair_code_hash, d.pair_expires_at = sha(token), "", None
    name = str(body.get("device_name") or "").strip()[:60]
    if name and d.name in ("", "New tablet"):
        d.name = name
    d.last_seen_at = now()
    outlet = db.get(m.Outlet, d.outlet_id)
    db.commit()
    return {"device_token": token, "device_id": d.id, "outlet_name": outlet.name}


@router.post("/api/bridge/poll")
def bridge_poll(body: dict = Body(default={}), authorization: str | None = Header(None), db: Session = Depends(get_db)):
    tok = authorization[7:].strip() if authorization and authorization.lower().startswith("bearer ") else ""
    d = db.scalar(select(m.BridgeDevice).where(m.BridgeDevice.token_hash == sha(tok), m.BridgeDevice.active.is_(True))) if tok else None
    if not d:
        raise HTTPException(401, "This tablet is not paired")
    oid = d.outlet_id
    d.last_seen_at, d.app_version = now(), str(body.get("app_version") or "")[:20]
    printers = {p.id: p for p in db.scalars(select(m.Printer).where(m.Printer.outlet_id == oid))}

    for r in (body.get("results") or [])[:200]:
        try:
            job = db.scalar(select(m.PrintJob).where(m.PrintJob.id == int(r.get("job_id")), m.PrintJob.outlet_id == oid))
        except (TypeError, ValueError):
            continue
        if not job or job.status not in ("sent", "queued"):
            continue                                   # already settled: a repeated answer changes nothing
        p = printers.get(job.printer_id)
        if r.get("ok"):
            job.status, job.error, job.done_at = "printed", "", now()
            if p:
                p.last_ok_at, p.last_error = now(), ""
        else:
            err = str(r.get("error") or "Printer did not answer")[:300]
            job.error = err
            if job.attempts >= printing.MAX_ATTEMPTS:
                job.status, job.done_at = "failed", now()
            else:
                job.status = "queued"                  # tried again after a short wait
            if p:
                p.last_error, p.last_error_at = err, now()

    printing.requeue_stale(db, oid)
    old = now() - timedelta(minutes=KOT_MAX_AGE_MIN)
    for job in db.scalars(select(m.PrintJob).where(m.PrintJob.outlet_id == oid, m.PrintJob.status == "queued", m.PrintJob.created_at < old)):
        job.status, job.done_at = "failed", now()
        job.error = (job.error + " / " if job.error else "") + f"Not printed within {KOT_MAX_AGE_MIN} minutes"
    db.flush()

    out = []
    q = (select(m.PrintJob).where(m.PrintJob.outlet_id == oid, m.PrintJob.status == "queued")
         .order_by(m.PrintJob.id).limit(40).with_for_update(skip_locked=True))
    for job in db.scalars(q):
        p = printers.get(job.printer_id)
        if not p or not p.active:
            job.status, job.error, job.done_at = "failed", "The printer was removed", now()
            continue
        if p.device_id and p.device_id != d.id:
            continue                                   # another tablet is in charge of this printer
        if job.attempts and job.sent_at and job.sent_at > now() - timedelta(seconds=min(4 * job.attempts, 20)):
            continue                                   # wait a little before trying a failing printer again
        job.status, job.attempts, job.sent_at, job.device_id = "sent", job.attempts + 1, now(), d.id
        out.append(printing.job_payload(job, p))
        if len(out) >= 10:
            break
    db.commit()
    return {"jobs": out, "poll_seconds": 2}


# ------------------------------------------------------------ shared: place an outside order

def menu_json(db: Session, outlet: m.Outlet, with_aliases: bool = False) -> dict:
    oid = outlet.id
    cats = list(db.scalars(select(m.Category).where(m.Category.outlet_id == oid, m.Category.active.is_(True)).order_by(m.Category.sort, m.Category.id)))
    items = list(db.scalars(select(m.Item).where(m.Item.outlet_id == oid, m.Item.active.is_(True)).order_by(m.Item.sort, m.Item.id)))
    groups = list(db.scalars(select(m.AddonGroup).where(m.AddonGroup.outlet_id == oid, m.AddonGroup.active.is_(True))))
    addons = list(db.scalars(select(m.Addon).where(m.Addon.outlet_id == oid, m.Addon.active.is_(True))))

    def item(x):
        d = {"id": x.id, "name": x.name, "category_id": x.category_id, "price": x.price, "takeaway_price": x.takeaway_price,
             "addon_group_ids": x.addon_group_ids or [], "sold_out": x.sold_out}
        if with_aliases:
            d["aliases"] = [a.strip() for a in (x.aliases or "").split(",") if a.strip()]
        return d
    return {"outlet": outlet.name, "currency": outlet.currency, "menu_version": outlet.menu_version,
            "categories": [{"id": c.id, "name": c.name} for c in cats], "items": [item(x) for x in items],
            "addon_groups": [{"id": g.id, "name": g.name, "min_select": g.min_select, "max_select": g.max_select} for g in groups],
            "addons": [{"id": a.id, "group_id": a.group_id, "name": a.name, "price": a.price} for a in addons]}


def place_outside_order(db: Session, outlet: m.Outlet, *, ref: str, source: str, order_type: str, table_id=None, label: str = "",
                        lines: list, note: str = "", auto_send: bool = True, by: str = "") -> dict:
    """All-or-nothing: if one line is wrong the whole order is refused and nothing reaches the kitchen."""
    ref = ref.strip()[:100]
    if ref:
        seen = db.scalar(select(m.ExternalRef).where(m.ExternalRef.outlet_id == outlet.id, m.ExternalRef.ref == ref))
        if seen:
            return {**seen.result, "duplicate": True}
    order = svc.open_order(db, outlet, order_type=order_type, table_id=table_id, label=label, source=source,
                           waiter=by or svc_label(source), note=note)
    made = svc.add_lines(db, outlet, order, lines, by=by or svc_label(source), status="new" if auto_send else "held")
    kots = svc.send_to_kitchen(db, outlet, order, by=by or svc_label(source), source=source) if auto_send else []
    db.flush()
    jobs = list(db.scalars(select(m.PrintJob).where(m.PrintJob.order_id == order.id, m.PrintJob.kind == "kot",
                                                    m.PrintJob.created_at >= now() - timedelta(seconds=5))))
    result = {"order_id": order.id, "bill_number": order.number, "label": order.label, "total": order.total,
              "accepted": True, "waiting_for_staff": not auto_send,
              "items": [{"name": i.name, "qty": i.qty, "note": i.note, "addons": [a["name"] for a in i.addons]} for i in made],
              "kitchen_tickets": [{"kot": k.number, "station": k.station_name} for k in kots],
              "no_printer_for": sorted({k.station_name for k in kots if any(j.status == "no_printer" and f"#{k.number} " in j.title for j in jobs)})}
    if ref:
        db.add(m.ExternalRef(outlet_id=outlet.id, ref=ref, order_id=order.id, result=result))
    try:
        db.commit()
    except IntegrityError:                              # the same reference arrived twice at the same moment
        db.rollback()
        seen = db.scalar(select(m.ExternalRef).where(m.ExternalRef.outlet_id == outlet.id, m.ExternalRef.ref == ref))
        if seen:
            return {**seen.result, "duplicate": True}
        raise HTTPException(409, "Order could not be saved. Send it again.")
    return result


def svc_label(source: str) -> str:
    return {"voice": "Voice", "qr": "QR", "api": "Online"}.get(source, source)


# ------------------------------------------------------------ customer QR page

def _qr_table(db: Session, token: str) -> tuple[m.DiningTable, m.Outlet]:
    t = db.scalar(select(m.DiningTable).where(m.DiningTable.qr_token == token, m.DiningTable.active.is_(True)))
    outlet = db.get(m.Outlet, t.outlet_id) if t else None
    if not t or not outlet or not outlet.active:
        raise HTTPException(404, "This QR code is no longer valid. Please ask the staff.")
    if business_paused(db, outlet.business_id):
        raise HTTPException(403, "Ordering from the table is not available right now. Please order with the staff.")
    return t, outlet


@router.get("/api/q/{token}")
def qr_menu(token: str, db: Session = Depends(get_db)):
    t, outlet = _qr_table(db, token)
    s = outlet.settings or {}
    from urllib.parse import quote
    shop = str(s.get("aisha_branch") or "")
    return {**menu_json(db, outlet), "table": t.name, "ordering": bool(s.get("qr_ordering", True)),
            "service_charge_bp": int(s.get("service_charge_bp") or 0),
            "aisha": f"/b/{quote(shop, safe='')}/table/{quote(t.name, safe='')}?k={quote(token, safe='')}" if shop else None}


@router.post("/api/q/{token}/order")
def qr_order(token: str, request: Request, body: dict = Body(...), db: Session = Depends(get_db)):
    t, outlet = _qr_table(db, token)
    s = outlet.settings or {}
    if not s.get("qr_ordering", True):
        raise HTTPException(403, "QR ordering is switched off. Please order with the staff.")
    if not limiter.check(f"qr:{token}", 8, 300) or not limiter.check("qrip:" + client_ip(request), 20, 300):
        raise HTTPException(429, "Too many orders in a short time. Please call the staff.")
    lines = [{"item_id": ln.get("item_id"), "qty": ln.get("qty", 1), "addon_ids": ln.get("addon_ids") or [],
              "note": ln.get("note", ""), "takeaway": bool(ln.get("takeaway"))} for ln in (body.get("lines") or [])[:40]]
    ref = str(body.get("client_ref") or "")
    return place_outside_order(db, outlet, ref=f"qr:{t.id}:{ref}" if ref else "", source="qr", order_type="dine_in", table_id=t.id,
                               lines=lines, auto_send=bool(s.get("qr_auto_accept", True)))


# ------------------------------------------------------------ order API (voice / other systems)

def api_outlet(x_api_key: str | None = Header(None), db: Session = Depends(get_db)) -> m.Outlet:
    key = (x_api_key or "").strip()
    outlet = db.scalar(select(m.Outlet).where(m.Outlet.api_key_hash == sha(key), m.Outlet.active.is_(True))) if key.startswith("mp_") else None
    if not outlet:
        raise HTTPException(401, "API key is missing or wrong")
    if business_paused(db, outlet.business_id):
        raise HTTPException(403, PAUSED)
    return outlet


@router.get("/api/v1/menu")
def v1_menu(outlet: m.Outlet = Depends(api_outlet), db: Session = Depends(get_db)):
    tables = [t.name for t in db.scalars(select(m.DiningTable).where(m.DiningTable.outlet_id == outlet.id, m.DiningTable.active.is_(True)))]
    return {**menu_json(db, outlet, with_aliases=True), "tables": tables}


@router.post("/api/v1/orders")
def v1_order(body: dict = Body(...), outlet: m.Outlet = Depends(api_outlet), db: Session = Depends(get_db)):
    """Send an order in. `external_ref` is required and makes a repeated send harmless."""
    ref = str(body.get("external_ref") or "").strip()
    if not ref:
        raise HTTPException(422, "external_ref is required (any unique text per order, so a retry is never booked twice)")
    if not limiter.check(f"v1:{outlet.id}", 120, 60):
        raise HTTPException(429, "Too many orders per minute")
    source = str(body.get("source") or "api")
    if source not in ("voice", "qr", "api"):
        raise HTTPException(422, "source must be voice, qr or api")
    order_type = str(body.get("order_type") or "dine_in")
    table = str(body.get("table") or "").strip()
    if order_type == "dine_in" and not table:
        raise HTTPException(422, "table is required for a dine-in order")
    return place_outside_order(db, outlet, ref="v1:" + ref, source=source, order_type=order_type,
                               label=table if order_type == "dine_in" else str(body.get("label") or ""),
                               lines=(body.get("items") or [])[:100], note=str(body.get("note") or ""))


@router.get("/api/v1/orders/{order_id}")
def v1_order_status(order_id: int, outlet: m.Outlet = Depends(api_outlet), db: Session = Depends(get_db)):
    order = svc.get_order(db, outlet.id, order_id)
    jobs = list(db.scalars(select(m.PrintJob).where(m.PrintJob.order_id == order.id, m.PrintJob.kind == "kot")))
    return {**svc.order_json(order), "kitchen_printing": [{"title": j.title, "status": j.status, "error": j.error} for j in jobs]}
