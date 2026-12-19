"""Print jobs: what to print (a printer-independent 'doc'), and turning it into ESC/POS bytes.

A doc is a list of lines:
  {"t": "text", "a": "l|c|r", "b": true, "s": 2}   text; s=2 prints double size
  {"l": "left", "r": "right", "b": true, "s": 2}   two columns on one line
  {"hr": "-"}                                       a full-width rule
  {"feed": 2}                                       blank lines
The tablet app only pushes bytes; all layout is decided here so every restaurant prints the same.
"""
from __future__ import annotations

import base64
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from .database import now

ESC, GS = b"\x1b", b"\x1d"
MAX_ATTEMPTS = 6
RESEND_AFTER_S = 45        # a job handed to a tablet with no answer goes back in the queue


def money(sen: int) -> str:
    sign = "-" if sen < 0 else ""
    sen = abs(int(sen))
    return f"{sign}{sen // 100:,}.{sen % 100:02d}"


def width_chars(paper_mm: int) -> int:
    return 32 if paper_mm <= 58 else 48


def _wrap(text: str, width: int) -> list[str]:
    out = []
    for para in str(text).split("\n"):
        line = ""
        for word in para.split(" "):
            while len(word) > width:
                if line:
                    out.append(line)
                    line = ""
                out.append(word[:width])
                word = word[width:]
            if not line:
                line = word
            elif len(line) + 1 + len(word) <= width:
                line += " " + word
            else:
                out.append(line)
                line = word
        out.append(line)
    return out


def _two_cols(left: str, right: str, width: int) -> list[str]:
    right = str(right)
    room = max(4, width - len(right) - 1)
    parts = _wrap(left, room)
    lines = [parts[0].ljust(room) + " " + right]
    lines += [p for p in parts[1:]]
    return lines


def to_text(doc: list, width: int = 48) -> str:
    """Plain text (screen preview, e-mail attachment)."""
    out = []
    for ln in doc:
        if "hr" in ln:
            out.append(str(ln["hr"] or "-")[0] * width)
        elif "feed" in ln:
            out += [""] * int(ln["feed"])
        elif "l" in ln:
            w = width // 2 if ln.get("s") == 2 else width
            out += _two_cols(ln["l"], ln.get("r", ""), w)
        else:
            w = width // 2 if ln.get("s") == 2 else width
            for part in _wrap(ln.get("t", ""), w):
                a = ln.get("a", "l")
                out.append(part.center(w).rstrip() if a == "c" else part.rjust(w) if a == "r" else part)
    return "\n".join(out)


def _enc(s: str) -> bytes:
    return s.encode("cp437", errors="replace")


def to_escpos(doc: list, paper_mm: int = 80, cut: bool = True, beep: bool = False) -> bytes:
    width = width_chars(paper_mm)
    b = bytearray(ESC + b"@")                       # reset
    if beep:
        b += ESC + b"B\x03\x02"                      # buzzer (ignored by printers without one)
    for ln in doc:
        if "hr" in ln:
            b += ESC + b"a\x00" + _enc(str(ln["hr"] or "-")[0] * width) + b"\n"
            continue
        if "feed" in ln:
            b += b"\n" * int(ln["feed"])
            continue
        big = ln.get("s") == 2
        w = width // 2 if big else width
        b += ESC + b"E" + (b"\x01" if ln.get("b") else b"\x00")
        b += GS + b"!" + (b"\x11" if big else b"\x00")
        if "l" in ln:
            b += ESC + b"a\x00"
            for part in _two_cols(ln["l"], ln.get("r", ""), w):
                b += _enc(part) + b"\n"
        else:
            b += ESC + b"a" + {"l": b"\x00", "c": b"\x01", "r": b"\x02"}[ln.get("a", "l")]
            for part in _wrap(ln.get("t", ""), w):
                b += _enc(part) + b"\n"
    b += GS + b"!\x00" + ESC + b"E\x00" + ESC + b"a\x00" + b"\n\n\n\n"
    if cut:
        b += GS + b"V\x42\x00"                       # feed and partial cut
    return bytes(b)


# ------------------------------------------------------------ documents

def local_time(outlet: m.Outlet, dt: datetime | None = None) -> datetime:
    return (dt or now()) + timedelta(minutes=outlet.tz_offset_min or 0)


def fmt_dt(outlet: m.Outlet, dt: datetime | None = None) -> str:
    return local_time(outlet, dt).strftime("%d/%m/%Y %I:%M %p")


SOURCE_LABEL = {"voice": "VOICE ORDER", "qr": "QR ORDER", "api": "ONLINE ORDER", "till": ""}


def kot_doc(outlet: m.Outlet, order: m.Order, kot: m.Kot, items: list[m.OrderItem], *, void: bool = False,
            reprint: bool = False) -> list:
    d: list = []
    if reprint:
        d.append({"t": "** REPRINT / CETAK SEMULA **", "a": "c", "b": True})
    if void:
        d.append({"t": "*** CANCEL / BATAL ***", "a": "c", "b": True, "s": 2})
    d.append({"t": kot.station_name or "KITCHEN", "a": "c", "b": True, "s": 2})
    d.append({"t": order.label or f"Bill {order.number}", "a": "c", "b": True, "s": 2})
    kind = {"dine_in": "DINE IN / MAKAN SINI", "takeaway": "TAKEAWAY / BUNGKUS", "delivery": "DELIVERY"}.get(order.order_type, "")
    d.append({"t": kind + (f" - {order.platform_name}" if order.platform_name else ""), "a": "c", "b": True})
    if SOURCE_LABEL.get(kot.source):
        d.append({"t": SOURCE_LABEL[kot.source], "a": "c"})
    d.append({"l": f"KOT #{kot.number}  Bill #{order.number}", "r": ""})
    d.append({"l": fmt_dt(outlet, kot.created_at), "r": kot.by[:14]})
    d.append({"hr": "="})
    for it in items:
        d.append({"t": f"{it.qty} x {it.name}", "b": True, "s": 2})
        for a in it.addons or []:
            d.append({"t": f"   + {a.get('name', '')}", "b": True})
        if it.takeaway and order.order_type == "dine_in":
            d.append({"t": "   >> BUNGKUS (takeaway)", "b": True})
        if it.note:
            d.append({"t": f"   ** {it.note} **", "b": True})
        if void and it.void_reason:
            d.append({"t": f"   reason: {it.void_reason}"})
        d.append({"hr": "-"})
    if order.note and not void:
        d.append({"t": f"NOTE: {order.note}", "b": True})
    d.append({"t": f"Items: {sum(i.qty for i in items)}", "a": "r"})
    return d


def bill_doc(outlet: m.Outlet, order: m.Order, *, receipt: bool = False, reprint: bool = False) -> list:
    s = outlet.settings or {}
    d: list = [{"t": s.get("receipt_title") or outlet.name, "a": "c", "b": True, "s": 2}]
    for line in (s.get("receipt_header") or outlet.address or "").split("\n"):
        if line.strip():
            d.append({"t": line.strip(), "a": "c"})
    if outlet.phone:
        d.append({"t": f"Tel: {outlet.phone}", "a": "c"})
    if s.get("tax_reg_no"):
        d.append({"t": f"SST No: {s['tax_reg_no']}", "a": "c"})
    d.append({"hr": "="})
    if reprint:
        d.append({"t": "** REPRINT / SALINAN **", "a": "c", "b": True})
    d.append({"t": "RECEIPT / RESIT" if receipt else "BILL (NOT PAID) / BIL", "a": "c", "b": True})
    d.append({"l": f"Bill #{order.number}", "r": order.label})
    d.append({"l": fmt_dt(outlet, order.closed_at if receipt else None), "r": order.waiter[:14]})
    d.append({"hr": "-"})
    for it in order.items:
        if it.status == "void":
            continue
        d.append({"l": f"{it.qty} x {it.name}", "r": money(it.qty * it.unit_price)})
        for a in it.addons or []:
            d.append({"l": f"   + {a.get('name', '')}", "r": money(it.qty * int(a.get("price", 0))) if a.get("price") else ""})
    d.append({"hr": "-"})
    d.append({"l": "Subtotal", "r": money(order.subtotal)})
    if order.discount:
        d.append({"l": "Discount", "r": "-" + money(order.discount)})
    if order.service:
        d.append({"l": "Service charge", "r": money(order.service)})
    if order.tax:
        d.append({"l": "Tax (SST)", "r": money(order.tax)})
    if order.rounding:
        d.append({"l": "Rounding", "r": money(order.rounding)})
    d.append({"l": f"TOTAL {outlet.currency}", "r": money(order.total), "b": True, "s": 2})
    if receipt:
        d.append({"hr": "-"})
        for p in order.payments:
            d.append({"l": p.method_name, "r": money(p.tendered or p.amount)})
            if p.change:
                d.append({"l": "Change / Baki", "r": money(p.change)})
    d.append({"hr": "="})
    for line in (s.get("receipt_footer") or "Terima kasih. Sila datang lagi!").split("\n"):
        d.append({"t": line.strip(), "a": "c"})
    return d


def text_doc(title: str, text: str) -> list:
    return [{"t": title, "a": "c", "b": True}, {"hr": "="}] + [{"t": ln} for ln in text.split("\n")]


def test_doc(outlet: m.Outlet, printer: m.Printer, stations: list[str]) -> list:
    return [
        {"t": "PRINTER TEST", "a": "c", "b": True, "s": 2},
        {"t": outlet.name, "a": "c"},
        {"hr": "="},
        {"l": "Printer", "r": printer.name},
        {"l": "Address", "r": printer.host if printer.conn == "lan" else printer.bt_mac},
        {"l": "Paper", "r": f"{printer.paper_mm} mm"},
        {"t": "Prints for: " + (", ".join(stations) if stations else "(no station uses this printer yet)")},
        {"hr": "-"},
        {"t": "If you can read this, the printer is connected correctly.", "a": "c"},
        {"t": fmt_dt(outlet), "a": "c"},
    ]


# ------------------------------------------------------------ queue

def queue_job(db: Session, outlet_id: int, printer_id: int | None, kind: str, title: str, doc: list,
              order_id: int | None = None, copies: int = 1) -> list[m.PrintJob]:
    """Always records the job. Without a printer it is kept as 'no_printer' so staff are told
    on screen that nothing came out, instead of the ticket vanishing silently."""
    printer = db.get(m.Printer, printer_id) if printer_id else None
    ok = bool(printer and printer.active and printer.outlet_id == outlet_id)
    jobs = []
    for _ in range(max(1, min(int(copies or 1), 5))):
        job = m.PrintJob(outlet_id=outlet_id, printer_id=printer.id if ok else None, kind=kind, title=title[:120],
                         doc=doc, order_id=order_id, status="queued" if ok else "no_printer",
                         error="" if ok else "No printer is set for this ticket")
        db.add(job)
        jobs.append(job)
    return jobs


def requeue_stale(db: Session, outlet_id: int) -> None:
    """A tablet took the job but never answered (battery died, Wi-Fi dropped): give it out again."""
    cutoff = now() - timedelta(seconds=RESEND_AFTER_S)
    for job in db.scalars(select(m.PrintJob).where(m.PrintJob.outlet_id == outlet_id, m.PrintJob.status == "sent",
                                                   m.PrintJob.sent_at < cutoff)):
        if job.attempts >= MAX_ATTEMPTS:
            job.status, job.error, job.done_at = "failed", job.error or "No answer from the tablet", now()
        else:
            job.status = "queued"


def job_payload(job: m.PrintJob, printer: m.Printer) -> dict:
    doc = list(job.doc or [])
    if job.attempts > 1:      # an earlier try may have reached the paper: mark this one so nobody cooks twice
        doc = [{"t": "(RESENT - check for duplicate / semak salinan)", "a": "c", "b": True}] + doc
    data = to_escpos(doc, printer.paper_mm, printer.cut, printer.beep and job.kind == "kot")
    return {"job_id": job.id, "kind": job.kind, "title": job.title,
            "printer": {"id": printer.id, "name": printer.name, "conn": printer.conn, "host": printer.host,
                        "port": printer.port or 9100, "bt_mac": printer.bt_mac},
            "data_b64": base64.b64encode(data).decode()}
