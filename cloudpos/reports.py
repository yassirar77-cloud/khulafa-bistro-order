"""Shift close, day close and sales figures. Figures come from payments actually taken,
so a report always adds up to the money in the drawer and in the bank."""
from __future__ import annotations

import html as html_mod
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from . import mailer
from . import models as m
from .database import now
from .orders import OPEN_STATES
from .printing import fmt_dt, money

NOTES = [10000, 5000, 2000, 1000, 500, 100]     # RM notes in sen; coins are entered as one amount


def _bump(d: dict, key: str, qty: int, amount: int) -> None:
    row = d.setdefault(key, {"name": key, "qty": 0, "amount": 0})
    row["qty"] += qty
    row["amount"] += amount


def figures(db: Session, outlet: m.Outlet, orders: list[m.Order], payments: list[m.Payment]) -> dict:
    cats: dict = {}
    items: dict = {}
    types: dict = {}
    sources: dict = {}
    platforms: dict = {}
    methods: dict = {}
    tot = {"bills": len(orders), "gross": 0, "discount": 0, "service": 0, "tax": 0, "rounding": 0, "total": 0}
    for o in orders:
        tot["gross"] += o.subtotal
        tot["discount"] += o.discount
        tot["service"] += o.service
        tot["tax"] += o.tax
        tot["rounding"] += o.rounding
        tot["total"] += o.total
        _bump(types, {"dine_in": "Dine-in", "takeaway": "Takeaway", "delivery": "Delivery"}[o.order_type], 1, o.total)
        _bump(sources, {"till": "Keyed in at till", "voice": "Voice order", "qr": "QR order", "api": "Online order"}.get(o.source, o.source), 1, o.total)
        if o.platform_name:
            _bump(platforms, o.platform_name, 1, o.total)
        for i in o.items:
            if i.status == "void":
                continue
            _bump(cats, i.category or "Other", i.qty, i.line_total)
            _bump(items, i.name, i.qty, i.line_total)
    for p in payments:
        row = methods.setdefault(p.method_name, {"name": p.method_name, "kind": p.kind, "qty": 0, "amount": 0})
        row["qty"] += 1
        row["amount"] += p.amount
    by_amount = lambda d: sorted(d.values(), key=lambda r: (-r["amount"], r["name"]))  # noqa: E731
    return {**tot, "methods": by_amount(methods), "categories": by_amount(cats), "items": by_amount(items),
            "types": by_amount(types), "sources": by_amount(sources), "platforms": by_amount(platforms),
            "cash_sales": sum(r["amount"] for r in methods.values() if r["kind"] == "cash"),
            "non_cash_sales": sum(r["amount"] for r in methods.values() if r["kind"] != "cash")}


def shift_summary(db: Session, outlet: m.Outlet, shift: m.Shift) -> dict:
    orders = list(db.scalars(select(m.Order).where(m.Order.outlet_id == outlet.id, m.Order.shift_id == shift.id,
                                                    m.Order.status == "paid").order_by(m.Order.id)))
    payments = list(db.scalars(select(m.Payment).where(m.Payment.outlet_id == outlet.id, m.Payment.shift_id == shift.id)))
    f = figures(db, outlet, orders, payments)
    moves = list(db.scalars(select(m.CashMove).where(m.CashMove.shift_id == shift.id).order_by(m.CashMove.id)))
    cash_in = sum(x.amount for x in moves if x.kind == "in")
    cash_out = sum(x.amount for x in moves if x.kind == "out")
    end = shift.closed_at or now()
    audits = list(db.scalars(select(m.Audit).where(m.Audit.outlet_id == outlet.id, m.Audit.at >= shift.opened_at, m.Audit.at <= end,
                                                    m.Audit.action.in_(("void_item", "void_bill", "discount", "reprint")))))
    pending = db.execute(select(func.count(m.Order.id), func.coalesce(func.sum(m.Order.total), 0)).where(
        m.Order.outlet_id == outlet.id, m.Order.status.in_(OPEN_STATES))).one()
    expected = shift.opening_float + f["cash_sales"] + cash_in - cash_out
    f.update({
        "shift_number": shift.number, "outlet": outlet.name, "currency": outlet.currency,
        "opened_at": fmt_dt(outlet, shift.opened_at), "closed_at": fmt_dt(outlet, shift.closed_at) if shift.closed_at else "",
        "opened_by": shift.opened_by, "closed_by": shift.closed_by,
        "opening_float": shift.opening_float, "cash_in": cash_in, "cash_out": cash_out,
        "cash_moves": [{"kind": x.kind, "amount": x.amount, "reason": x.reason, "by": x.by} for x in moves],
        "expected_cash": expected, "counted_cash": shift.counted_cash,
        "difference": (shift.counted_cash - expected) if shift.counted_cash is not None else None,
        "closing_float": shift.closing_float, "denominations": shift.denominations or {},
        "pending_bills": pending[0], "pending_amount": pending[1],
        "void_count": sum(1 for a in audits if a.action.startswith("void")),
        "void_amount": sum(a.amount for a in audits if a.action.startswith("void")),
        "voids": [{"who": a.who, "detail": a.detail, "amount": a.amount} for a in audits if a.action.startswith("void")],
        "reprints": sum(1 for a in audits if a.action == "reprint"),
    })
    return f


def merge(summaries: list[dict]) -> dict:
    """Day close = the shifts of the day added together."""
    out: dict = {}
    for s in summaries:
        for k, v in s.items():
            if isinstance(v, bool) or v is None:
                continue
            if isinstance(v, int):
                out[k] = out.get(k, 0) + v
            elif isinstance(v, list) and v and isinstance(v[0], dict) and "amount" in v[0] and "name" in v[0]:
                acc = {r["name"]: dict(r) for r in out.get(k, [])}
                for r in v:
                    if r["name"] in acc:
                        acc[r["name"]]["qty"] += r.get("qty", 0)
                        acc[r["name"]]["amount"] += r["amount"]
                    else:
                        acc[r["name"]] = dict(r)
                out[k] = sorted(acc.values(), key=lambda r: (-r["amount"], r["name"]))
    return out


# ------------------------------------------------------------ text + html

def _row(label: str, value: str, width: int = 44) -> str:
    return f"{label:<22}: {value:>{width - 24}}"


def summary_text(s: dict, title: str) -> str:
    L = ["=" * 44, title.center(44), s.get("outlet", "").center(44), "=" * 44]
    if s.get("shift_number") and "SHIFT" in title:
        L += [_row("SHIFT NO", str(s["shift_number"])), _row("OPENED", f'{s.get("opened_at", "")}'),
              _row("CLOSED", f'{s.get("closed_at", "")}'), _row("CASHIER", s.get("closed_by") or s.get("opened_by") or "-"), "=" * 44]
    L += [_row("BILLS PAID", str(s.get("bills", 0))), _row("GROSS SALES", money(s.get("gross", 0))),
          _row("DISCOUNT", "-" + money(s.get("discount", 0))), _row("SERVICE CHARGE", money(s.get("service", 0))),
          _row("TAX", money(s.get("tax", 0))), _row("ROUNDING", money(s.get("rounding", 0))),
          _row("TOTAL SALES", money(s.get("total", 0))), "-" * 44, "PAYMENTS"]
    for r in s.get("methods", []):
        L.append(_row("  " + r["name"][:20], money(r["amount"])))
    L += ["-" * 44, _row("OPENING FLOAT", money(s.get("opening_float", 0))), _row("CASH SALES", money(s.get("cash_sales", 0))),
          _row("CASH IN (+)", money(s.get("cash_in", 0))), _row("CASH OUT (-)", money(s.get("cash_out", 0))),
          _row("CASH EXPECTED", money(s.get("expected_cash", 0)))]
    if s.get("counted_cash") is not None:
        L += [_row("CASH COUNTED", money(s["counted_cash"])), _row("BALANCE +/-", money(s.get("difference") or 0))]
    L += [_row("CLOSING FLOAT", money(s.get("closing_float", 0))), "-" * 44,
          _row("BILLS STILL OPEN", f'{s.get("pending_bills", 0)} / {money(s.get("pending_amount", 0))}'),
          _row("CANCELLED ITEMS", f'{s.get("void_count", 0)} / {money(s.get("void_amount", 0))}'),
          _row("REPRINTS", str(s.get("reprints", 0)))]
    den = s.get("denominations") or {}
    if den and "SHIFT" in title:
        L += ["", "CASH COUNT"]
        for note in NOTES:
            n = int(den.get(str(note), 0) or 0)
            L.append(f"  RM {note // 100:<4} x {n:<5} = {money(note * n):>12}")
        L.append(f"  COINS            = {money(int(den.get('coins', 0) or 0)):>12}")
    for key, head in (("types", "BY ORDER TYPE"), ("sources", "HOW ORDERS CAME IN"), ("platforms", "DELIVERY PLATFORMS"),
                      ("categories", "SALES BY CATEGORY"), ("items", "SALES BY ITEM")):
        rows = s.get(key) or []
        if not rows:
            continue
        L += ["", "=" * 44, head, f'{"NAME":<26}{"QTY":>6}{"AMOUNT":>12}', "-" * 44]
        for r in rows:
            L.append(f'{r["name"][:25]:<26}{r["qty"]:>6}{money(r["amount"]):>12}')
    for v in s.get("voids") or []:
        if v is s["voids"][0]:
            L += ["", "=" * 44, "CANCELLED (after sent to kitchen)", "-" * 44]
        L.append(f'{v["who"][:12]:<13}{v["detail"][:21]:<21}{money(v["amount"]):>10}')
    for mv in s.get("cash_moves") or []:
        if mv is s["cash_moves"][0]:
            L += ["", "=" * 44, "CASH IN / OUT", "-" * 44]
        L.append(f'{mv["kind"].upper():<4}{mv["reason"][:28]:<29}{money(mv["amount"]):>11}')
    return "\n".join(L) + "\n"


def summary_html(s: dict, title: str) -> str:
    e = html_mod.escape
    cur = e(s.get("currency", "MYR"))

    def table(rows):
        return "<table style='border-collapse:collapse;width:100%;max-width:520px'>" + "".join(
            f"<tr><td style='padding:6px 8px;border-bottom:1px solid #e5e7eb'>{e(a)}</td>"
            f"<td style='padding:6px 8px;border-bottom:1px solid #e5e7eb;text-align:right;font-variant-numeric:tabular-nums'>{e(b)}</td></tr>"
            for a, b in rows) + "</table>"
    diff = s.get("difference")
    head = [("Total sales", f"{cur} {money(s.get('total', 0))}"), ("Bills paid", str(s.get("bills", 0))),
            ("Discount", "-" + money(s.get("discount", 0))), ("Tax", money(s.get("tax", 0)))]
    cash = [("Opening float", money(s.get("opening_float", 0))), ("Cash sales", money(s.get("cash_sales", 0))),
            ("Cash in", money(s.get("cash_in", 0))), ("Cash out", "-" + money(s.get("cash_out", 0))),
            ("Cash expected", money(s.get("expected_cash", 0)))]
    if s.get("counted_cash") is not None:
        cash += [("Cash counted", money(s["counted_cash"])), ("Balance +/-", money(diff or 0))]
    warn = ""
    if diff:
        warn = (f"<p style='background:#fef3c7;padding:10px 12px;border-radius:8px'><b>Cash is "
                f"{'over' if diff > 0 else 'short'} by {cur} {money(abs(diff))}</b></p>")
    if s.get("pending_bills"):
        warn += (f"<p style='background:#fee2e2;padding:10px 12px;border-radius:8px'>{s['pending_bills']} bill(s) still open, "
                 f"{cur} {money(s.get('pending_amount', 0))} not yet paid.</p>")
    parts = [f"<div style='font-family:system-ui,Arial,sans-serif;color:#111827'><h2 style='margin:0'>{e(title)}</h2>",
             f"<p style='color:#6b7280;margin:4px 0 14px'>{e(s.get('outlet', ''))}"
             + (f" &middot; shift {s.get('shift_number')} &middot; {e(s.get('opened_at', ''))} to {e(s.get('closed_at', ''))}" if s.get("closed_at") else "")
             + "</p>", warn, table(head), "<h3>Payments</h3>", table([(r["name"], money(r["amount"])) for r in s.get("methods", [])] or [("No payments", "-")]),
             "<h3>Cash drawer</h3>", table(cash),
             "<h3>Checks</h3>", table([("Cancelled after sent to kitchen", f"{s.get('void_count', 0)} / {money(s.get('void_amount', 0))}"),
                                       ("Reprints", str(s.get("reprints", 0)))])]
    for key, head_txt in (("sources", "How orders came in"), ("categories", "Sales by category")):
        if s.get(key):
            parts += [f"<h3>{head_txt}</h3>", table([(f"{r['name']} ({r['qty']})", money(r["amount"])) for r in s[key]])]
    parts.append("<p style='color:#6b7280'>Full item-by-item report is attached.</p></div>")
    return "".join(parts)


# ------------------------------------------------------------ e-mail

def recipients(db: Session, outlet_id: int, kind: str) -> list[str]:
    col = m.ReportEmail.shift_close if kind == "shift_close" else m.ReportEmail.day_close
    return [r.email for r in db.scalars(select(m.ReportEmail).where(m.ReportEmail.outlet_id == outlet_id,
                                                                    m.ReportEmail.active.is_(True), col.is_(True)))]


def email_report(db: Session, outlet: m.Outlet, kind: str, ref_id: int | None, summary: dict, title: str,
                 background: bool = True) -> m.EmailLog | None:
    """Queue the report e-mail. Never raises: a mail problem must not block closing the shift."""
    to = recipients(db, outlet.id, kind)
    stamp = fmt_dt(outlet)
    subject = f"{outlet.name} - {title} - {stamp}"
    if not to:
        log = m.EmailLog(outlet_id=outlet.id, kind=kind, ref_id=ref_id, to="", subject=subject, status="no_recipient",
                         error="No e-mail address is set under Settings > Report e-mails")
        db.add(log)
        db.commit()
        return log
    log = m.EmailLog(outlet_id=outlet.id, kind=kind, ref_id=ref_id, to=", ".join(to), subject=subject)
    if not mailer.configured():
        log.status, log.error = "not_set_up", "E-mail sending is not set up on the server"
    db.add(log)
    db.commit()
    if log.status == "not_set_up":
        return log
    text = summary_text(summary, title)
    args = (log.id, to, subject, text, summary_html(summary, title),
            f"{outlet.code}-{kind}-{(now() + timedelta(minutes=outlet.tz_offset_min)).strftime('%Y%m%d-%H%M')}.txt", text,
            mailer.mail_from(outlet.name))
    if background:
        mailer.deliver_in_background(*args)
    else:
        mailer.deliver(*args, tries=1)
        db.refresh(log)
    return log


# ------------------------------------------------------------ periods

def local_day_bounds(outlet: m.Outlet, day: str | None) -> tuple[datetime, datetime]:
    off = timedelta(minutes=outlet.tz_offset_min or 0)
    d = datetime.strptime(day, "%Y-%m-%d") if day else (now() + off).replace(hour=0, minute=0, second=0, microsecond=0)
    return d - off, d - off + timedelta(days=1)


def period_figures(db: Session, outlet: m.Outlet, start: datetime, end: datetime) -> dict:
    orders = list(db.scalars(select(m.Order).where(m.Order.outlet_id == outlet.id, m.Order.status == "paid",
                                                    m.Order.closed_at >= start, m.Order.closed_at < end)))
    ids = [o.id for o in orders]
    payments = list(db.scalars(select(m.Payment).where(m.Payment.outlet_id == outlet.id, m.Payment.at >= start, m.Payment.at < end))) if ids else []
    f = figures(db, outlet, orders, payments)
    f.update({"outlet": outlet.name, "currency": outlet.currency})
    return f
