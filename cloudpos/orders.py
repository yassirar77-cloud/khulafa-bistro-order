"""Order rules shared by the till, the QR page and the voice / online order API.

One rule above all: what was ordered is what is written down. An item that is not on the
menu is refused with a clear message; nothing is ever swapped for something similar."""
from __future__ import annotations

from fastapi import HTTPException
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from . import models as m
from . import printing
from .database import now

ORDER_TYPES = ("dine_in", "takeaway", "delivery")
OPEN_STATES = ("open", "billed")


def mul_bp(x: int, bp: int) -> int:
    """x * bp / 10000, rounded half up, whole sen."""
    return (x * bp + 5000) // 10000


def next_seq(db: Session, outlet: m.Outlet, col: str) -> int:
    c = getattr(m.Outlet, col)
    val = db.execute(update(m.Outlet).where(m.Outlet.id == outlet.id).values({col: c + 1}).returning(c)).scalar_one()
    db.refresh(outlet)
    return val


def lock_outlet(db: Session, outlet: m.Outlet) -> None:
    """Serialise changes per outlet on Postgres (SQLite already allows one writer at a time)."""
    db.execute(select(m.Outlet.id).where(m.Outlet.id == outlet.id).with_for_update())


def get_order(db: Session, outlet_id: int, order_id: int, lock: bool = False) -> m.Order:
    q = select(m.Order).where(m.Order.id == order_id, m.Order.outlet_id == outlet_id)
    if lock:
        q = q.with_for_update()
    order = db.scalar(q)
    if not order:
        raise HTTPException(404, "Bill not found")
    return order


def need_open(order: m.Order) -> None:
    if order.status not in OPEN_STATES:
        raise HTTPException(409, f"Bill #{order.number} is already {order.status}. It cannot be changed.")


# ------------------------------------------------------------ totals

def recalc(order: m.Order, outlet: m.Outlet) -> None:
    s = outlet.settings or {}
    live = [i for i in order.items if i.status != "void"]
    subtotal = sum(i.line_total for i in live)
    if order.discount_kind == "percent":
        discount = mul_bp(subtotal, min(max(order.discount_value, 0), 10000))
    elif order.discount_kind == "amount":
        discount = min(max(order.discount_value, 0), subtotal)
    else:
        discount = 0
    base = subtotal - discount
    sc_bp = int(s.get("service_charge_bp") or 0)
    if order.order_type != "dine_in" and not s.get("service_on_takeaway"):
        sc_bp = 0
    service = mul_bp(base, sc_bp)
    inclusive = bool(s.get("tax_inclusive"))
    by_rate: dict[int, int] = {}
    for i in live:
        if i.tax_bp:
            by_rate[i.tax_bp] = by_rate.get(i.tax_bp, 0) + i.line_total
    tax = 0
    for bp, amount in by_rate.items():
        share = amount * base // subtotal if subtotal else 0      # after discount
        share += mul_bp(share, sc_bp)                             # service charge is taxed too
        tax += (share * bp + (10000 + bp) // 2) // (10000 + bp) if inclusive else mul_bp(share, bp)
    raw = base + service + (0 if inclusive else tax)
    rounded = ((raw + 2) // 5) * 5 if s.get("rounding_5sen", True) else raw
    order.subtotal, order.discount, order.service, order.tax = subtotal, discount, service, tax
    order.rounding, order.total = rounded - raw, rounded


# ------------------------------------------------------------ menu lookups

def norm(text: str) -> str:
    return " ".join(str(text or "").lower().replace("-", " ").split())


def find_item(db: Session, outlet_id: int, *, item_id=None, name=None) -> m.Item:
    if item_id:
        it = db.scalar(select(m.Item).where(m.Item.id == int(item_id), m.Item.outlet_id == outlet_id))
        if not it or not it.active:
            raise HTTPException(422, f"Item {item_id} is not on the menu")
        return it
    want = norm(name)
    if not want:
        raise HTTPException(422, "An item has no name")
    hits = []
    for it in db.scalars(select(m.Item).where(m.Item.outlet_id == outlet_id, m.Item.active.is_(True))):
        names = [norm(it.name)] + [norm(a) for a in (it.aliases or "").split(",") if a.strip()]
        if want in names:
            hits.append(it)
    if not hits:
        raise HTTPException(422, f'"{name}" is not on the menu')
    if len(hits) > 1:
        raise HTTPException(422, f'"{name}" matches more than one menu item: ' + ", ".join(h.name for h in hits))
    return hits[0]


def station_for(db: Session, outlet: m.Outlet, item: m.Item) -> int | None:
    if item.station_id:
        return item.station_id
    if item.category_id:
        cat = db.get(m.Category, item.category_id)
        if cat and cat.station_id:
            return cat.station_id
    return (outlet.settings or {}).get("default_station_id")


def tax_for(db: Session, outlet: m.Outlet, item: m.Item) -> int:
    tax_id = item.tax_id or (outlet.settings or {}).get("default_tax_id")
    if not tax_id:
        return 0
    tax = db.get(m.Tax, tax_id)
    return tax.rate_bp if tax and tax.active and tax.outlet_id == outlet.id else 0


# ------------------------------------------------------------ open / add

def open_order(db: Session, outlet: m.Outlet, *, order_type: str, table_id=None, label: str = "",
               platform_id=None, source: str = "till", waiter: str = "", note: str = "") -> m.Order:
    if order_type not in ORDER_TYPES:
        raise HTTPException(422, "Order type must be dine_in, takeaway or delivery")
    lock_outlet(db, outlet)
    table = None
    if order_type == "dine_in":
        if table_id:
            table = db.scalar(select(m.DiningTable).where(m.DiningTable.id == int(table_id), m.DiningTable.outlet_id == outlet.id))
        elif label:
            table = db.scalar(select(m.DiningTable).where(m.DiningTable.outlet_id == outlet.id, m.DiningTable.active.is_(True),
                                                          m.DiningTable.name.ilike(label.strip())))
        if not table or not table.active:
            raise HTTPException(422, f'Table "{label or table_id}" does not exist. Add it under Floor > Tables first.')
        existing = db.scalar(select(m.Order).where(m.Order.outlet_id == outlet.id, m.Order.table_id == table.id,
                                                   m.Order.status.in_(OPEN_STATES)))
        if existing:
            return existing
    platform_name = ""
    if platform_id:
        p = db.scalar(select(m.DeliveryPlatform).where(m.DeliveryPlatform.id == int(platform_id), m.DeliveryPlatform.outlet_id == outlet.id))
        if not p:
            raise HTTPException(422, "Delivery platform not found")
        platform_name = p.name
    number = next_seq(db, outlet, "bill_seq")
    if table:
        label = table.name
    elif not label.strip():
        label = {"takeaway": "Takeaway", "delivery": platform_name or "Delivery"}[order_type] + f" {number}"
    order = m.Order(outlet_id=outlet.id, number=number, order_type=order_type, table_id=table.id if table else None,
                    label=label.strip()[:60], platform_id=int(platform_id) if platform_id else None,
                    platform_name=platform_name, source=source, waiter=waiter[:80], note=note[:300])
    db.add(order)
    db.flush()
    return order


def add_lines(db: Session, outlet: m.Outlet, order: m.Order, lines: list[dict], *, by: str, status: str = "new") -> list[m.OrderItem]:
    need_open(order)
    if not lines:
        raise HTTPException(422, "Nothing to add")
    if len(lines) > 100:
        raise HTTPException(422, "Too many lines in one order")
    made = []
    for ln in lines:
        item = find_item(db, outlet.id, item_id=ln.get("item_id"), name=ln.get("name"))
        if item.sold_out:
            raise HTTPException(422, f"{item.name} is sold out")
        try:
            qty = int(ln.get("qty", 1))
        except (TypeError, ValueError):
            raise HTTPException(422, f"Quantity for {item.name} is not a number")
        if not 1 <= qty <= 99:
            raise HTTPException(422, f"Quantity for {item.name} must be 1 to 99")
        takeaway = bool(ln.get("takeaway")) or order.order_type != "dine_in"
        price = item.takeaway_price if (takeaway and item.takeaway_price is not None) else item.price
        addons = _pick_addons(db, outlet.id, item, ln)
        cat = db.get(m.Category, item.category_id) if item.category_id else None
        oi = m.OrderItem(order=order, outlet_id=outlet.id, item_id=item.id, name=item.name, category=cat.name if cat else "",
                         qty=qty, unit_price=price, addons=addons, addons_price=sum(a["price"] for a in addons),
                         tax_bp=tax_for(db, outlet, item), note=str(ln.get("note") or "").strip()[:200], takeaway=takeaway,
                         station_id=station_for(db, outlet, item), status=status, added_by=by[:80])
        db.add(oi)
        made.append(oi)
    if order.status == "billed":
        order.status = "open"            # the printed bill is out of date now
    db.flush()
    recalc(order, outlet)
    return made


def _pick_addons(db: Session, outlet_id: int, item: m.Item, ln: dict) -> list[dict]:
    allowed = set(item.addon_group_ids or [])
    groups = {g.id: g for g in db.scalars(select(m.AddonGroup).where(m.AddonGroup.outlet_id == outlet_id, m.AddonGroup.active.is_(True)))
              if g.id in allowed}
    rows = [a for a in db.scalars(select(m.Addon).where(m.Addon.outlet_id == outlet_id, m.Addon.active.is_(True)))
            if a.group_id in groups]
    chosen = []
    for aid in ln.get("addon_ids") or []:
        hit = next((a for a in rows if a.id == int(aid)), None)
        if not hit:
            raise HTTPException(422, f"That add-on is not available for {item.name}")
        chosen.append(hit)
    for nm in ln.get("addons") or []:
        hits = [a for a in rows if norm(a.name) == norm(nm)]
        if len(hits) != 1:
            raise HTTPException(422, f'Add-on "{nm}" is not available for {item.name}')
        chosen.append(hits[0])
    counts: dict[int, int] = {}
    for a in chosen:
        counts[a.group_id] = counts.get(a.group_id, 0) + 1
    for gid, g in groups.items():
        n = counts.get(gid, 0)
        if n < g.min_select:
            raise HTTPException(422, f"{item.name}: choose at least {g.min_select} from {g.name}")
        if g.max_select and n > g.max_select:
            raise HTTPException(422, f"{item.name}: choose at most {g.max_select} from {g.name}")
    return [{"id": a.id, "name": a.name, "price": a.price} for a in chosen]


# ------------------------------------------------------------ kitchen

def send_to_kitchen(db: Session, outlet: m.Outlet, order: m.Order, *, by: str, source: str = "till",
                    from_status: str = "new") -> list[m.Kot]:
    """Every unsent item goes on exactly one kitchen ticket, one ticket per station."""
    todo = [i for i in order.items if i.status == from_status]
    if not todo:
        return []
    by_station: dict[int | None, list[m.OrderItem]] = {}
    for it in todo:
        by_station.setdefault(it.station_id, []).append(it)
    kots = []
    for sid, items in by_station.items():
        station = db.get(m.Station, sid) if sid else None
        if station and (station.outlet_id != outlet.id or not station.active):
            station = None
        kot = m.Kot(outlet_id=outlet.id, order_id=order.id, number=next_seq(db, outlet, "kot_seq"),
                    station_id=station.id if station else None, station_name=station.name if station else "KITCHEN",
                    by=by[:80], source=source)
        db.add(kot)
        db.flush()
        for it in items:
            it.status, it.kot_id = "sent", kot.id
        printing.queue_job(db, outlet.id, station.printer_id if station else None, "kot",
                           f"KOT #{kot.number} {order.label} ({kot.station_name})",
                           printing.kot_doc(outlet, order, kot, items), order.id, station.copies if station else 1)
        kots.append(kot)
    return kots


def void_item(db: Session, outlet: m.Outlet, order: m.Order, item: m.OrderItem, *, by: str, reason: str) -> None:
    need_open(order)
    if item.status == "void":
        return
    was_sent = item.status == "sent"
    item.status, item.void_reason, item.void_by = "void", reason[:200], by[:80]
    if was_sent:
        station = db.get(m.Station, item.station_id) if item.station_id else None
        kot = m.Kot(outlet_id=outlet.id, order_id=order.id, number=next_seq(db, outlet, "kot_seq"),
                    station_id=station.id if station else None, station_name=station.name if station else "KITCHEN",
                    by=by[:80], source="till")
        db.add(kot)
        db.flush()
        printing.queue_job(db, outlet.id, station.printer_id if station else None, "kot",
                           f"CANCEL {item.qty} x {item.name} {order.label}",
                           printing.kot_doc(outlet, order, kot, [item], void=True), order.id)
    if order.status == "billed":
        order.status = "open"
    recalc(order, outlet)


def void_order(db: Session, outlet: m.Outlet, order: m.Order, *, by: str, reason: str) -> None:
    need_open(order)
    for it in list(order.items):
        if it.status != "void":
            void_item(db, outlet, order, it, by=by, reason=reason)
    order.status, order.void_reason, order.void_by, order.closed_at = "void", reason[:200], by[:80], now()
    recalc(order, outlet)


# ------------------------------------------------------------ pay

def open_shift(db: Session, outlet_id: int) -> m.Shift | None:
    return db.scalar(select(m.Shift).where(m.Shift.outlet_id == outlet_id, m.Shift.closed_at.is_(None)).order_by(m.Shift.id.desc()))


def pay(db: Session, outlet: m.Outlet, order: m.Order, payments: list[dict], *, by: str) -> m.Order:
    need_open(order)
    shift = open_shift(db, outlet.id)
    if not shift:
        raise HTTPException(409, "No shift is open. Open the shift first, then take payment.")
    if any(i.status == "held" for i in order.items):
        raise HTTPException(409, "This bill has QR items waiting to be accepted. Accept or remove them first.")
    send_to_kitchen(db, outlet, order, by=by)
    recalc(order, outlet)
    if not [i for i in order.items if i.status != "void"]:
        raise HTTPException(409, "This bill has no items. Cancel it instead.")
    if not payments:
        raise HTTPException(422, "Choose a payment method")
    rows = []
    for p in payments:
        method = db.scalar(select(m.PaymentMethod).where(m.PaymentMethod.id == int(p.get("method_id") or 0),
                                                         m.PaymentMethod.outlet_id == outlet.id, m.PaymentMethod.active.is_(True)))
        if not method:
            raise HTTPException(422, "Payment method not found")
        try:
            amount = int(p.get("amount"))
        except (TypeError, ValueError):
            raise HTTPException(422, "Payment amount is not a number")
        if amount <= 0:
            raise HTTPException(422, "Payment amount must be more than zero")
        rows.append((method, amount, str(p.get("ref") or "")[:80]))
    non_cash = sum(a for mth, a, _ in rows if mth.kind != "cash")
    cash = sum(a for mth, a, _ in rows if mth.kind == "cash")
    if non_cash > order.total:
        raise HTTPException(422, f"Card / QR amount {printing.money(non_cash)} is more than the bill {printing.money(order.total)}")
    if non_cash + cash < order.total:
        raise HTTPException(422, f"Short by {printing.money(order.total - non_cash - cash)}")
    change = non_cash + cash - order.total
    for method, amount, ref in rows:
        applied, chg = amount, 0
        if method.kind == "cash" and change:
            chg = min(change, amount)
            applied, change = amount - chg, change - chg
        db.add(m.Payment(outlet_id=outlet.id, order=order, shift_id=shift.id, method_id=method.id, method_name=method.name,
                         kind=method.kind, amount=applied, tendered=amount, change=chg, ref=ref, by=by[:80]))
    order.status, order.closed_at, order.shift_id = "paid", now(), shift.id
    db.flush()
    return order


# ------------------------------------------------------------ output

def order_json(order: m.Order, brief: bool = False) -> dict:
    live = [i for i in order.items if i.status != "void"]
    d = {
        "id": order.id, "number": order.number, "order_type": order.order_type, "table_id": order.table_id,
        "label": order.label, "platform_name": order.platform_name, "source": order.source, "status": order.status,
        "waiter": order.waiter, "note": order.note, "subtotal": order.subtotal, "discount": order.discount,
        "discount_kind": order.discount_kind, "discount_value": order.discount_value, "service": order.service,
        "tax": order.tax, "rounding": order.rounding, "total": order.total,
        "opened_at": order.opened_at.isoformat() + "Z", "closed_at": order.closed_at.isoformat() + "Z" if order.closed_at else None,
        "item_count": sum(i.qty for i in live), "unsent": sum(1 for i in live if i.status == "new"),
        "held": sum(1 for i in live if i.status == "held"),
        "kots": len({i.kot_id for i in live if i.kot_id}),
    }
    if not brief:
        d["items"] = [{"id": i.id, "item_id": i.item_id, "name": i.name, "qty": i.qty, "unit_price": i.unit_price,
                       "addons": i.addons, "addons_price": i.addons_price, "note": i.note, "takeaway": i.takeaway,
                       "status": i.status, "line_total": i.line_total, "void_reason": i.void_reason} for i in order.items]
        d["payments"] = [{"method": p.method_name, "kind": p.kind, "amount": p.amount, "tendered": p.tendered,
                          "change": p.change} for p in order.payments]
    return d
