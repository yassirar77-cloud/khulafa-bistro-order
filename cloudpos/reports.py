"""Shift close, day close and sales figures. Figures come from payments actually taken,
so a report always adds up to the money in the drawer and in the bank."""
from __future__ import annotations

import difflib
import html as html_mod
import io
import re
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
    staff: dict = {}
    tables: dict = {}
    hours: dict = {}
    off = timedelta(minutes=outlet.tz_offset_min or 0)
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
        _bump(staff, o.waiter or "Till", 1, o.total)
        _bump(tables, o.label or "-", 1, o.total)
        _bump(hours, ((o.closed_at or o.opened_at) + off).strftime("%H:00"), 1, o.total)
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
    numbers = {o.id: o.number for o in orders}
    non_cash = [{"bill": numbers.get(p.order_id, 0), "at": (p.at + off).strftime("%d/%m %H:%M"), "method": p.method_name, "amount": p.amount}
                for p in sorted(payments, key=lambda p: p.at) if p.kind != "cash"]
    return {**tot, "staff": by_amount(staff), "tables": by_amount(tables), "hours": sorted(hours.values(), key=lambda r: r["name"]),
            "non_cash_payments": non_cash, "methods": by_amount(methods), "categories": by_amount(cats), "items": by_amount(items),
            "types": by_amount(types), "sources": by_amount(sources), "platforms": by_amount(platforms),
            "cash_sales": sum(r["amount"] for r in methods.values() if r["kind"] == "cash"),
            "non_cash_sales": sum(r["amount"] for r in methods.values() if r["kind"] != "cash")}


# ------------------------------------------------------------ shift times (e.g. 07:00 and 19:00)

GRACE = timedelta(minutes=90)        # a shift opened up to 1.5 hours early still counts as the next one
SLOT_NAMES = {1: ["Day"], 2: ["Morning", "Night"], 3: ["Morning", "Evening", "Night"]}


def parse_times(text: str) -> list[int]:
    """'07:00,19:00' -> [420, 1140]. Raises ValueError on anything else."""
    out = set()
    for part in str(text or "").replace(";", ",").replace(" ", ",").split(","):
        if not part:
            continue
        h, _, mi = part.partition(":")
        h, mi = int(h), int(mi or 0)
        if not (0 <= h <= 23 and 0 <= mi <= 59):
            raise ValueError(part)
        out.add(h * 60 + mi)
    if len(out) > 4:
        raise ValueError("too many")
    return sorted(out)


def shift_times(outlet: m.Outlet) -> list[int]:
    v = (outlet.settings or {}).get("shift_times", "07:00,19:00")
    try:
        return parse_times(v)
    except ValueError:
        return []


def slot(outlet: m.Outlet, at: datetime) -> dict:
    """Which shift of which business day a shift opened at `at` (UTC) belongs to, and when it falls due.
    The night shift that runs past midnight belongs to the day it started on."""
    off = timedelta(minutes=outlet.tz_offset_min or 0)
    times = shift_times(outlet)
    local = at + off
    if not times:
        return {"business_day": local.strftime("%Y-%m-%d"), "period": "", "due_at": None}
    t = local + GRACE
    midnight = t.replace(hour=0, minute=0, second=0, microsecond=0)
    tod = t.hour * 60 + t.minute
    idx = max((i for i, x in enumerate(times) if x <= tod), default=None)
    if idx is None:
        idx, midnight = len(times) - 1, midnight - timedelta(days=1)
    start = midnight + timedelta(minutes=times[idx])
    due = midnight + timedelta(minutes=times[idx + 1]) if idx + 1 < len(times) else midnight + timedelta(days=1, minutes=times[0])
    names = SLOT_NAMES.get(len(times)) or [f"Shift {i + 1}" for i in range(len(times))]
    return {"business_day": start.strftime("%Y-%m-%d"), "period": names[idx], "due_at": due - off}


def shift_summary(db: Session, outlet: m.Outlet, shift: m.Shift) -> dict:
    orders = list(db.scalars(select(m.Order).where(m.Order.outlet_id == outlet.id, m.Order.shift_id == shift.id,
                                                    m.Order.status == "paid").order_by(m.Order.id)))
    payments = list(db.scalars(select(m.Payment).where(m.Payment.outlet_id == outlet.id, m.Payment.shift_id == shift.id)))
    f = figures(db, outlet, orders, payments)
    moves = list(db.scalars(select(m.CashMove).where(m.CashMove.shift_id == shift.id).order_by(m.CashMove.id)))
    cash_in = sum(x.amount for x in moves if x.kind == "in")
    cash_out = sum(x.amount for x in moves if x.kind == "out")
    online_out = sum(x.amount for x in moves if x.kind == "bank")
    exp_cats: dict = {}
    for x in moves:
        if x.kind in ("out", "bank"):
            _bump(exp_cats, EXPENSE_TYPES.get(x.category or "", "Other expense"), 1, x.amount)
    end = shift.closed_at or now()
    audits = list(db.scalars(select(m.Audit).where(m.Audit.outlet_id == outlet.id, m.Audit.at >= shift.opened_at, m.Audit.at <= end,
                                                    m.Audit.action.in_(("void_item", "void_bill", "discount", "reprint")))))
    pending = db.execute(select(func.count(m.Order.id), func.coalesce(func.sum(m.Order.total), 0)).where(
        m.Order.outlet_id == outlet.id, m.Order.status.in_(OPEN_STATES))).one()
    expected = shift.opening_float + f["cash_sales"] + cash_in - cash_out
    sl = slot(outlet, shift.opened_at)
    f.update({
        "business_day": sl["business_day"], "period": sl["period"],
        "shift_number": shift.number, "outlet": outlet.name, "currency": outlet.currency,
        "opened_at": fmt_dt(outlet, shift.opened_at), "closed_at": fmt_dt(outlet, shift.closed_at) if shift.closed_at else "",
        "opened_by": shift.opened_by, "closed_by": shift.closed_by,
        "opening_float": shift.opening_float, "cash_in": cash_in, "cash_out": cash_out,
        "cash_moves": [{"kind": x.kind, "amount": x.amount, "reason": x.reason, "by": x.by,
                        "type": EXPENSE_TYPES.get(x.category or "", "Other expense") if x.kind != "in" else ""} for x in moves],
        "paid_out": [r for r in sorted(_group(moves, "out").values(), key=lambda r: (-r["amount"], r["name"]))],
        "paid_online": [r for r in sorted(_group(moves, "bank").values(), key=lambda r: (-r["amount"], r["name"]))],
        "expense_types": sorted(exp_cats.values(), key=lambda r: (-r["amount"], r["name"])),
        "online_out": online_out, "expenses": cash_out + online_out, "net_after_expenses": f["total"] - cash_out - online_out,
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


EXPENSE_TYPES = {"purchase": "Supplier / purchase", "staff": "Staff (advance, salary)", "other": "Other expense"}


def _pct(part: int, whole: int) -> str:
    return f"{part * 100 / whole:.1f} %" if whole else "-"


def expense_lines(s: dict, width: int = 44) -> list[str]:
    """Expenses against sales: the same block on the shift, day and monthly reports."""
    total, cash, online = s.get("total", 0), s.get("cash_out", 0), s.get("online_out", 0)
    L = ["EXPENSES AGAINST SALES", _row("TOTAL SALES", money(total), width), _row("PAID OUT CASH (-)", money(cash), width),
         _row("PAID ONLINE (-)", money(online), width), _row("TOTAL EXPENSES", money(cash + online), width),
         _row("NET AFTER EXPENSES", money(total - cash - online), width), _row("EXPENSES % OF SALES", _pct(cash + online, total), width)]
    for r in s.get("expense_types") or []:
        L.append(_row("  " + r["name"][:20], money(r["amount"]), width))
    return L


def _group(moves, kind: str) -> dict:
    d: dict = {}
    for x in moves:
        if x.kind == kind:
            _bump(d, (x.reason or "-").strip().upper()[:40], 1, x.amount)
    return d


def shift_title(s: dict) -> str:
    return f'{s["period"].upper()} SHIFT CLOSE {s["shift_number"]}' if s.get("period") else f'SHIFT CLOSE {s.get("shift_number", "")}'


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
                out[k] = sorted(acc.values(), key=(lambda r: r["name"]) if k == "hours" else (lambda r: (-r["amount"], r["name"])))
    return out


# ------------------------------------------------------------ text + html

def _row(label: str, value: str, width: int = 44) -> str:
    return f"{label:<22}: {value:>{width - 24}}"


def summary_text(s: dict, title: str) -> str:
    L = ["=" * 44, title.center(44), s.get("outlet", "").center(44), "=" * 44]
    if s.get("shift_number") and "SHIFT" in title:
        if s.get("period"):
            L += [_row("SHIFT", f'{s["period"].upper()} {_dmy(s.get("business_day", ""))}')]
        L += [_row("SHIFT NO", str(s["shift_number"])), _row("OPENED", f'{s.get("opened_at", "")}'),
              _row("CLOSED", f'{s.get("closed_at", "")}'), _row("CASHIER", s.get("closed_by") or s.get("opened_by") or "-"), "=" * 44]
    L += [_row("BILLS PAID", str(s.get("bills", 0))), _row("GROSS SALES", money(s.get("gross", 0))),
          _row("DISCOUNT", "-" + money(s.get("discount", 0))), _row("SERVICE CHARGE", money(s.get("service", 0))),
          _row("TAX", money(s.get("tax", 0))), _row("ROUNDING", money(s.get("rounding", 0))),
          _row("TOTAL SALES", money(s.get("total", 0))),
          _row("AVERAGE BILL", money(round(s.get("total", 0) / s["bills"]) if s.get("bills") else 0)), "-" * 44, "PAYMENTS"]
    for r in s.get("methods", []):
        L.append(_row("  " + r["name"][:20], money(r["amount"])))
    L += ["-" * 44, _row("CASH SALES", money(s.get("cash_sales", 0))), _row("CASH OUT (-)", money(s.get("cash_out", 0))),
          _row("NET CASH", money(s.get("cash_sales", 0) - s.get("cash_out", 0))),
          _row("OPENING FLOAT (+)", money(s.get("opening_float", 0))), _row("CASH IN (+)", money(s.get("cash_in", 0))),
          _row("CASH EXPECTED", money(s.get("expected_cash", 0)))]
    if s.get("counted_cash") is not None:
        L += [_row("CASH COUNTED", money(s["counted_cash"])), _row("BALANCE +/-", money(s.get("difference") or 0))]
    L += [_row("CLOSING FLOAT", money(s.get("closing_float", 0))), "-" * 44, *expense_lines(s), "-" * 44,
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
                      ("categories", "SALES BY CATEGORY"), ("items", "SALES BY ITEM"), ("staff", "SALES BY STAFF"),
                      ("tables", "SALES BY TABLE"), ("hours", "SALES BY HOUR")):
        rows = s.get(key) or []
        if not rows:
            continue
        if key == "items":
            rows = sorted(rows, key=lambda r: r["name"].lower())
        L += ["", "=" * 44, head, f'{"NAME":<26}{"QTY":>6}{"AMOUNT":>12}', "-" * 44]
        for r in rows:
            L.append(f'{r["name"][:25]:<26}{r["qty"]:>6}{money(r["amount"]):>12}')
    for v in s.get("voids") or []:
        if v is s["voids"][0]:
            L += ["", "=" * 44, "CANCELLED (after sent to kitchen)", "-" * 44]
        L.append(f'{v["who"][:12]:<13}{v["detail"][:21]:<21}{money(v["amount"]):>10}')
    for kind, head in (("out", "PAID OUT - CASH FROM THE DRAWER"), ("bank", "PAID ONLINE - BANK TRANSFER"), ("in", "CASH PUT INTO THE DRAWER")):
        rows = [mv for mv in s.get("cash_moves") or [] if mv["kind"] == kind]
        if rows:
            L += ["", "=" * 44, head, f'{"DESCRIPTION":<25}{"BY":<8}{"AMOUNT":>11}', "-" * 44]
            L += [f'{mv["reason"][:24]:<25}{mv["by"][:7]:<8}{money(mv["amount"]):>11}' for mv in rows]
            L += ["-" * 44, _row("TOTAL", money(sum(mv["amount"] for mv in rows)))]
    for p in s.get("non_cash_payments") or []:
        if p is s["non_cash_payments"][0]:
            L += ["", "=" * 44, "QR / CARD / ONLINE PAYMENTS", f'{"BILL":<7}{"TIME":<13}{"PAID BY":<13}{"AMOUNT":>11}', "-" * 44]
        L.append(f'{p["bill"]:<7}{p["at"]:<13}{p["method"][:12]:<13}{money(p["amount"]):>11}')
    return "\n".join(L) + "\n"


def _dmy(day: str) -> str:
    try:
        return datetime.strptime(day, "%Y-%m-%d").strftime("%d/%m/%Y")
    except ValueError:
        return day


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
    cash = [("Cash sales", money(s.get("cash_sales", 0))), ("Cash out", "-" + money(s.get("cash_out", 0))),
            ("Net cash", money(s.get("cash_sales", 0) - s.get("cash_out", 0))),
            ("Opening float", money(s.get("opening_float", 0))), ("Cash in", money(s.get("cash_in", 0))),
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
             + (f" &middot; {e(s['period'])} shift {e(_dmy(s.get('business_day', '')))}" if s.get("period") and s.get("closed_at") else "")
             + (f" &middot; shift {s.get('shift_number')} &middot; {e(s.get('opened_at', ''))} to {e(s.get('closed_at', ''))}" if s.get("closed_at") else "")
             + "</p>", warn, table(head), "<h3>Payments</h3>", table([(r["name"], money(r["amount"])) for r in s.get("methods", [])] or [("No payments", "-")]),
             "<h3>Expenses against sales</h3>", table([("Total sales", money(s.get("total", 0))), ("Paid out in cash", "-" + money(s.get("cash_out", 0))),
                                                       ("Paid online (bank transfer)", "-" + money(s.get("online_out", 0))),
                                                       ("Net after expenses", money(s.get("total", 0) - s.get("cash_out", 0) - s.get("online_out", 0))),
                                                       ("Expenses % of sales", _pct(s.get("cash_out", 0) + s.get("online_out", 0), s.get("total", 0)))]),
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
    """Shift reports go to the 'shift close' addresses; day and month reports to the 'day close' ones.
    An outlet with no address at all sends to the owner's sign-in e-mail, so a new shop is never silent."""
    rows = list(db.scalars(select(m.ReportEmail).where(m.ReportEmail.outlet_id == outlet_id)))
    if not rows:
        outlet = db.get(m.Outlet, outlet_id)
        return [u.email for u in db.scalars(select(m.User).where(m.User.business_id == outlet.business_id).order_by(m.User.id).limit(3))]
    want = "shift_close" if kind == "shift_close" else "day_close"
    return [r.email for r in rows if r.active and getattr(r, want)]


def email_report(db: Session, outlet: m.Outlet, kind: str, ref_id: int | None, summary: dict, title: str,
                 background: bool = True, text: str | None = None, html: str | None = None) -> m.EmailLog | None:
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
    text = text or summary_text(summary, title)
    args = (log.id, to, subject, text, html or summary_html(summary, title),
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


# ------------------------------------------------------------ monthly report (from closed shifts)

def shift_day(outlet: m.Outlet, sh: m.Shift) -> tuple[str, str]:
    s = sh.summary or {}
    if s.get("business_day"):
        return s["business_day"], s.get("period", "")
    sl = slot(outlet, sh.opened_at)
    return sl["business_day"], sl["period"]


def month_report(db: Session, outlet: m.Outlet, month: str) -> dict:
    """Every closed shift whose business day is in `month` ('2026-11'), added together."""
    first = datetime.strptime(month + "-01", "%Y-%m-%d")
    off = timedelta(minutes=outlet.tz_offset_min or 0)
    lo, hi = first - off - timedelta(days=2), (first + timedelta(days=33)) - off
    shifts = [sh for sh in db.scalars(select(m.Shift).where(m.Shift.outlet_id == outlet.id, m.Shift.closed_at.is_not(None),
                                                            m.Shift.opened_at >= lo, m.Shift.opened_at < hi).order_by(m.Shift.id))
              if shift_day(outlet, sh)[0].startswith(month)]
    days: dict = {}
    rows = []
    for sh in shifts:
        day, period = shift_day(outlet, sh)
        s = sh.summary or {}
        d = days.setdefault(day, {"day": day, "bills": 0, "total": 0, "paid_out": 0, "paid_online": 0, "tax": 0, "difference": 0})
        d["paid_online"] += s.get("online_out", 0)
        d["bills"] += s.get("bills", 0)
        d["total"] += s.get("total", 0)
        d["paid_out"] += s.get("cash_out", 0)
        d["tax"] += s.get("tax", 0)
        d["difference"] += s.get("difference") or 0
        rows.append({"day": day, "period": period, "number": sh.number, "total": s.get("total", 0), "paid_out": s.get("cash_out", 0),
                     "counted_cash": s.get("counted_cash"), "difference": s.get("difference") or 0, "by": sh.closed_by})
    r = merge([sh.summary or {} for sh in shifts])
    for k in ("methods", "categories", "items", "staff", "paid_out", "paid_online", "expense_types"):
        r.setdefault(k, [])
    r.update({"outlet": outlet.name, "address": outlet.address, "currency": outlet.currency, "month": month,
              "month_name": first.strftime("%b %Y"), "days": [days[k] for k in sorted(days)], "shifts": rows,
              "total": r.get("total", 0), "bills": r.get("bills", 0), "tax": r.get("tax", 0), "discount": r.get("discount", 0),
              "cash_out": r.get("cash_out", 0), "online_out": r.get("online_out", 0),
              "expenses": r.get("cash_out", 0) + r.get("online_out", 0),
              "net_after_expenses": r.get("total", 0) - r.get("cash_out", 0) - r.get("online_out", 0), "difference": sum(x["difference"] for x in rows)})
    return r


def month_text(r: dict) -> str:
    W = 52
    L = [f'MONTHLY REPORT ON {r["month_name"]}'.center(W), r["outlet"].center(W)]
    L += [ln.strip().center(W) for ln in (r.get("address") or "").splitlines() if ln.strip()]
    L += ["=" * W, f'{"DATE":<11}{"SALE":>11}{"CASH OUT":>10}{"ONLINE":>10}{"NET":>10}', "=" * W]
    for d in r["days"]:
        L.append(f'{_dmy(d["day"]):<11}{money(d["total"]):>11}{money(d["paid_out"]):>10}{money(d.get("paid_online", 0)):>10}'
                 f'{money(d["total"] - d["paid_out"] - d.get("paid_online", 0)):>10}')
    L += ["=" * W, *expense_lines(r, W), "=" * W, _row("BILLS PAID", str(r["bills"]), W), _row("TAX (in sales)", money(r["tax"]), W),
          _row("DISCOUNT GIVEN", money(r["discount"]), W),
          _row("CASH OVER/SHORT", money(r["difference"]), W), "=" * W, "PAYMENTS RECEIVED"]
    for x in r["methods"]:
        L.append(_row(" TOTAL " + x["name"].upper()[:14], money(x["amount"]), W))
    L += ["=" * W, _row("TOTAL NON-CASH", money(r.get("non_cash_sales", 0)), W), _row("TOTAL CASH", money(r.get("cash_sales", 0)), W)]
    for key, head_txt, tot in (("paid_out", "PAID OUT - CASH FROM THE DRAWER", r["cash_out"]), ("paid_online", "PAID ONLINE - BANK TRANSFER", r["online_out"])):
        L += ["", "=" * W, head_txt, f'{"DESCRIPTION":<35}{"TIMES":>5}{"AMOUNT":>12}', "=" * W]
        for x in sorted(r[key], key=lambda x: x["name"]):
            L.append(f'{x["name"][:34]:<35}{x["qty"]:>5}{money(x["amount"]):>12}')
        L += ["=" * W, _row("TOTAL", money(tot), W)]
    L += ["", "=" * W, "SHIFT BY SHIFT", f'{"DATE":<11}{"SHIFT":<9}{"SALE":>11}{"+/-":>8}  {"BY":<5}', "=" * W]
    for x in r["shifts"]:
        L.append(f'{_dmy(x["day"]):<11}{(x["period"] or str(x["number"]))[:8]:<9}{money(x["total"]):>11}{money(x["difference"]):>8}  {x["by"][:5]}')
    for key, head_txt in (("categories", "GROUPWISE ITEM SALES"), ("items", "ITEMWISE MONTHLY SALES"), ("staff", "STAFF MONTHLY SALES")):
        rows = r.get(key) or []
        if key == "items":
            rows = sorted(rows, key=lambda x: x["name"].lower())
        L += ["", "=" * W, head_txt, f'{"NAME":<27}{"QTY":>7}{"AMOUNT":>12}', "=" * W]
        for x in rows:
            L.append(f'{x["name"][:26]:<27}{x["qty"]:>7}{money(x["amount"]):>12}')
    return "\n".join(L) + "\n"


def month_html(r: dict) -> str:
    e = html_mod.escape
    cur = e(r.get("currency", "MYR"))
    td = "padding:5px 8px;border-bottom:1px solid #e5e7eb"
    num = td + ";text-align:right;font-variant-numeric:tabular-nums"

    def table(head, rows):
        return ("<table style='border-collapse:collapse;width:100%;max-width:560px'><tr>"
                + "".join(f"<th style='{td if i == 0 else num};text-align:{'left' if i == 0 else 'right'}'>{e(h)}</th>" for i, h in enumerate(head)) + "</tr>"
                + "".join("<tr>" + "".join(f"<td style='{td if i == 0 else num}'>{e(str(c))}</td>" for i, c in enumerate(row)) + "</tr>" for row in rows)
                + "</table>")
    parts = [f"<div style='font-family:system-ui,Arial,sans-serif;color:#111827'><h2 style='margin:0'>Monthly report - {e(r['month_name'])}</h2>",
             f"<p style='color:#6b7280;margin:4px 0 14px'>{e(r['outlet'])}</p>",
             table(["", cur], [("Total sales", money(r["total"])), ("Paid out in cash", "-" + money(r["cash_out"])),
                               ("Paid online (bank transfer)", "-" + money(r["online_out"])),
                               ("Net after expenses", money(r["net_after_expenses"])),
                               ("Expenses % of sales", _pct(r["expenses"], r["total"])), ("Bills paid", r["bills"]),
                               ("Cash over / short", money(r["difference"]))]),
             "<h3>Payments received</h3>", table(["", cur], [(x["name"], money(x["amount"])) for x in r["methods"]] or [("No payments", "-")]),
             "<h3>Expenses by type</h3>", table(["", cur], [(x["name"], money(x["amount"])) for x in r["expense_types"]] or [("No expenses keyed in", "-")]),
             "<h3>Day by day</h3>", table(["Date", "Sale", "Cash out", "Online", "Net"], [(_dmy(d["day"]), money(d["total"]), money(d["paid_out"]),
                                          money(d.get("paid_online", 0)), money(d["total"] - d["paid_out"] - d.get("paid_online", 0))) for d in r["days"]]),
             "<h3>Sales by category</h3>", table(["", "Qty", cur], [(x["name"], x["qty"], money(x["amount"])) for x in r["categories"]]),
             "<p style='color:#6b7280'>The full report with every item, staff and paid-out line is attached.</p></div>"]
    return "".join(parts)


def email_month(db: Session, outlet: m.Outlet, month: str, background: bool = True) -> m.EmailLog | None:
    r = month_report(db, outlet, month)
    return email_report(db, outlet, "month", int(month.replace("-", "")), r, f'MONTHLY REPORT {r["month_name"]}',
                        background=background, text=month_text(r), html=month_html(r))


# ------------------------------------------------------------ accounting book (for the auditor's software)

_DROP = {"PAY", "TO", "LP", "OT", "ADVANCE", "ADD", "SALARY", "BAL", "SDN", "BHD", "FOR", "THE", "AND", "ENTERPRISE", "ENTERPRISES"}


def _tokens(text: str) -> list[str]:
    return [w for w in re.sub(r"[^A-Z0-9]+", " ", (text or "").upper()).split() if w not in _DROP and len(w) > 1]


def match_payee(reason: str, payees: list) -> object | None:
    """Find the supplier a cashier meant, even when typed differently ('pay to ayam berlain sdn' -> AYAM BERLIAN).
    Every word of the payee's name must be in what was typed (small spelling slips allowed); the longest name wins."""
    said = _tokens(reason)
    best = None
    for p in payees:
        want = _tokens(p.name)
        if want and all(any(w == x or (len(w) >= 4 and difflib.SequenceMatcher(None, w, x).ratio() >= 0.8) for x in said) for w in want):
            if best is None or len(want) > len(_tokens(best.name)):
                best = p
    return best


def accounts_book(db: Session, outlet: m.Outlet, month: str) -> dict:
    """Every pay-out of the month as a payment voucher, and every day's sales as receipts, with account codes."""
    first = datetime.strptime(month + "-01", "%Y-%m-%d")
    off = timedelta(minutes=outlet.tz_offset_min or 0)
    st = outlet.settings or {}
    hand, bank = st.get("acc_cash_in_hand", "1-52000"), st.get("acc_cash_at_bank", "1-51000")
    shifts = [sh for sh in db.scalars(select(m.Shift).where(m.Shift.outlet_id == outlet.id, m.Shift.opened_at >= first - off - timedelta(days=2),
                                                            m.Shift.opened_at < first + timedelta(days=33) - off).order_by(m.Shift.id))
              if (sh.summary or {}).get("business_day", slot(outlet, sh.opened_at)["business_day"]).startswith(month)]
    day_of = {sh.id: (sh.summary or {}).get("business_day") or slot(outlet, sh.opened_at)["business_day"] for sh in shifts}
    payees = list(db.scalars(select(m.Payee).where(m.Payee.outlet_id == outlet.id, m.Payee.active.is_(True))))
    payments, n = [], 0
    moves = list(db.scalars(select(m.CashMove).where(m.CashMove.shift_id.in_(list(day_of) or [0]), m.CashMove.kind.in_(("out", "bank")))
                            .order_by(m.CashMove.id)))
    for mv in moves:
        n += 1
        p = match_payee(mv.reason, payees)
        code = (p.account_code if p else "") or (st.get("acc_other_expense", "") if (mv.category or "other") == "other" else "")
        payments.append({
            "voucher": f"PV{month[2:4]}{month[5:7]}-{n:03d}", "date": day_of[mv.shift_id],
            "from_code": hand if mv.kind == "out" else bank, "from_name": "Cash in hand" if mv.kind == "out" else "Cash at bank",
            "pay_to": p.name if p else ("cash transaction" if mv.kind == "out" else "online transaction"),
            "account_code": code, "account_name": (p.account_name if p else "") or EXPENSE_TYPES.get(mv.category or "", "Other expense"),
            "amount": mv.amount, "memo": mv.reason, "by": mv.by,
            "check": "" if p and code else ("Supplier not in the list" if not p else "Supplier has no account code")})
    receipts = []
    by_day: dict = {}
    for sh in shifts:
        if not sh.closed_at:
            continue
        for r in (sh.summary or {}).get("methods", []):
            row = by_day.setdefault((day_of[sh.id], r["name"]), {"kind": r.get("kind", ""), "amount": 0})
            row["amount"] += r["amount"]
    for i, ((day, name), row) in enumerate(sorted(by_day.items()), 1):
        cash = row["kind"] == "cash"
        receipts.append({"voucher": f"OR{month[2:4]}{month[5:7]}-{i:03d}", "date": day, "to_code": hand if cash else bank,
                         "to_name": "Cash in hand" if cash else "Cash at bank", "account_code": st.get("acc_sales", ""),
                         "description": f"Daily sales - {name}", "amount": row["amount"]})
    diffs = [{"date": day_of[sh.id], "shift": (sh.summary or {}).get("period") or str(sh.number), "by": sh.closed_by,
              "amount": (sh.summary or {}).get("difference") or 0} for sh in shifts if sh.closed_at and (sh.summary or {}).get("difference")]
    return {"outlet": outlet.name, "month": month, "month_name": first.strftime("%b %Y"), "payments": payments, "receipts": receipts,
            "cash_differences": diffs, "to_check": sum(1 for x in payments if x["check"]),
            "total_paid": sum(x["amount"] for x in payments), "total_received": sum(x["amount"] for x in receipts),
            "open_shifts": sum(1 for sh in shifts if not sh.closed_at)}


def accounts_xlsx(book: dict) -> bytes:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    bold, warn = Font(bold=True), PatternFill("solid", fgColor="FDE68A")

    def sheet(ws, title, head, rows, widths):
        ws.title = title
        ws.append(head)
        for c in ws[1]:
            c.font = bold
        for r in rows:
            ws.append(r)
        for i, w in enumerate(widths):
            ws.column_dimensions[chr(65 + i)].width = w
        ws.freeze_panes = "A2"
    day = lambda d: datetime.strptime(d, "%Y-%m-%d")                                  # noqa: E731
    ws = wb.active
    sheet(ws, "Bank Payment", ["Voucher No", "Date", "Account", "Account Name", "Pay To", "Line Account", "Line Name", "Amount", "Memo",
                               "Journal Memo", "Keyed By", "Check"],
          [[p["voucher"], day(p["date"]), p["from_code"], p["from_name"], p["pay_to"], p["account_code"], p["account_name"], p["amount"] / 100,
            p["memo"], f'Payment: {p["pay_to"]}', p["by"], p["check"]] for p in book["payments"]], [13, 12, 10, 14, 30, 13, 26, 12, 34, 34, 12, 28])
    for row in ws.iter_rows(min_row=2):
        row[1].number_format, row[7].number_format = "DD/MM/YYYY", "#,##0.00"
        if row[11].value:
            for c in row:
                c.fill = warn
    ws = wb.create_sheet()
    sheet(ws, "Daily Sales", ["Receipt No", "Date", "Deposit To", "Deposit To Name", "Description", "Sales Account", "Amount"],
          [[r["voucher"], day(r["date"]), r["to_code"], r["to_name"], r["description"], r["account_code"], r["amount"] / 100] for r in book["receipts"]],
          [13, 12, 11, 16, 30, 14, 12])
    for row in ws.iter_rows(min_row=2):
        row[1].number_format, row[6].number_format = "DD/MM/YYYY", "#,##0.00"
    ws = wb.create_sheet()
    sheet(ws, "Cash Over-Short", ["Date", "Shift", "Closed By", "Amount (+ over / - short)"],
          [[day(d["date"]), d["shift"], d["by"], d["amount"] / 100] for d in book["cash_differences"]], [12, 12, 16, 24])
    for row in ws.iter_rows(min_row=2):
        row[0].number_format, row[3].number_format = "DD/MM/YYYY", "#,##0.00"
    ws = wb.create_sheet()
    sheet(ws, "Summary", ["", ""], [["Outlet", book["outlet"]], ["Month", book["month_name"]], ["Total received (sales)", book["total_received"] / 100],
                                    ["Total paid out", book["total_paid"] / 100], ["Net", (book["total_received"] - book["total_paid"]) / 100],
                                    ["Payment lines to check", book["to_check"]]], [28, 26])
    out = io.BytesIO()
    wb.save(out)
    return out.getvalue()
