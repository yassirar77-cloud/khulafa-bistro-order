"""
Kitchen / Manager live order dashboard (KDS).

Every voice order is already saved in the `orders` table with its
table_number. This module shows all tables' orders on one screen,
oldest first (first in, first out), like a fast-food kitchen screen,
and lets staff move each order through:

    pending (NEW) -> preparing -> ready -> completed
                 \\-> cancelled

Telegram notifications keep working as before; this is an extra screen.

Optional protection: set env var KDS_PIN. The dashboard then asks for
the PIN once and sends it in the X-KDS-PIN header.
"""
import os
import time
import sqlite3
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Request
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel

import branches
import db

router = APIRouter()

TABLE_COUNT = 90          # tables T01..T90

ACTIVE_STATUSES = ("pending", "preparing", "ready")
DONE_STATUSES = ("completed", "cancelled")
ALLOWED_STATUSES = set(ACTIVE_STATUSES) | set(DONE_STATUSES)


def _db():
    return db.connect()


def branch_pin(branch: Optional[str]) -> str:
    """A branch's own staff PIN (KDS_PIN_VISTA, KDS_PIN_SEK6, ...); without one, the shared KDS_PIN."""
    b = branches.pick(branch)
    shop = branches.shop(b)
    if shop:                        # a subscriber restaurant has its own PIN, never the shared one
        return shop["pin"]
    return os.environ.get(f"KDS_PIN_{b.upper()}", "") or os.environ.get("KDS_PIN", "")


def _check_pin(pin: Optional[str], branch: Optional[str] = None) -> None:
    expected = branch_pin(branch)
    if not expected:
        return
    master = os.environ.get("KDS_MASTER_PIN", "")          # the owner's PIN opens every branch
    if pin != expected and not (master and pin == master):
        raise HTTPException(status_code=401, detail="Wrong or missing PIN")


def _utc_iso(ts: Optional[str]) -> Optional[str]:
    """SQLite CURRENT_TIMESTAMP is UTC 'YYYY-MM-DD HH:MM:SS'; mark it as UTC."""
    if not ts:
        return None
    return ts.replace(" ", "T") + ("" if ts.endswith("Z") else "Z")


def valid_table(table: str) -> bool:
    import re
    m = re.fullmatch(r"T(\d{2})", table or "")
    return bool(m) and 1 <= int(m.group(1)) <= TABLE_COUNT


def display_no(order_id: int) -> str:
    """Short number customers see (#042) - same on kitchen screen, TV board and phone."""
    return f"{order_id % 1000:03d}"


def _load_items(conn, order_ids, branch=None):
    if not order_ids:
        return {}
    marks = ",".join("?" * len(order_ids))
    rows = conn.execute(
        f"""
        SELECT oi.order_id, COALESCE(oi.item_name, m.name, '-') AS name, oi.quantity, oi.price, oi.note,
               m.category
        FROM order_items oi
        LEFT JOIN menu_items m ON m.id = oi.menu_item_id
        WHERE oi.order_id IN ({marks})
        ORDER BY oi.id
        """,
        list(order_ids),
    ).fetchall()
    MENU = branches.engine(branch).MENU          # that branch's POS button names
    out: dict = {}
    for r in rows:
        menu = MENU.get((r["name"] or "").lower().strip(), {})
        pos_name = menu.get("pos_name") or r["name"]
        takeaway = menu.get("takeaway_price")
        if takeaway is not None and abs((r["price"] or 0) - takeaway) < 0.005 and takeaway != menu.get("price"):
            pos_name = menu.get("takeaway_pos_name") or pos_name     # charged as bungkus: the "( T )" button
        out.setdefault(r["order_id"], []).append({
            "name": r["name"],
            "pos_name": pos_name,                            # the button name on the POS
            "qty": r["quantity"],
            "price": r["price"],
            "note": r["note"],
            "category": r["category"],
        })
    return out


def _load_order_notes(conn, order_ids):
    """Whole-order remarks the customer gave Aisha ("semua bungkus", "cepat sikit")."""
    if not order_ids:
        return {}
    try:
        marks = ",".join("?" * len(order_ids))
        rows = conn.execute(
            f"SELECT order_id, notes FROM order_tracking WHERE status = 'customer_note' "
            f"AND order_id IN ({marks}) ORDER BY id", list(order_ids)).fetchall()
        return {r["order_id"]: r["notes"] for r in rows}
    except Exception:
        return {}                                   # tracking table not present (older DB)


@router.get("/dashboard")
def serve_dashboard():
    return FileResponse("static/dashboard.html")


@router.get("/api/kds/config")
def kds_config(branch: Optional[str] = None):
    """Tells the page whether a PIN is needed (never reveals the PIN), and the branch's name."""
    b = branches.pick(branch)
    return {"tables": TABLE_COUNT, "pin_required": bool(branch_pin(b)),
            "branch": b, "branch_name": branches.name(b),
            "table_from": branches.tables(b)[0], "table_to": branches.tables(b)[1],
            "table_runs": branches.table_runs(b), "branches": branches.public_list(b),
            "active": branches.open_for_orders(b)}


# When each shop's cashier screen (or the cashier phone app) last asked for its orders. The screens ask every
# 4 seconds, so a shop not heard from for a while has no screen open: its new orders would wait unseen
# (Jakel, 20 Dec: an order sat 3 hours because no screen was open there).
_LAST_LOOK: dict = {}
_STARTED = time.time()
SCREEN_GONE_S = 45


def screen_open(branch) -> bool:
    """Is a cashier screen of this shop watching for orders right now? Right after a restart nobody has
    asked yet, so the shop is taken as watched for the first minute."""
    b = branches.pick(branch)
    seen = _LAST_LOOK.get(b)
    if seen is None:
        return time.time() - _STARTED < 60
    return time.time() - seen < SCREEN_GONE_S


@router.get("/api/kds/orders")
def kds_orders(
    view: str = "active",
    table: Optional[str] = None,
    limit: int = 100,
    branch: Optional[str] = None,
    x_kds_pin: Optional[str] = Header(default=None),
):
    """
    view=active -> NEW / PREPARING / READY, oldest first (FIFO queue)
    view=done   -> completed / cancelled today, newest first
    """
    if (branch or "").endswith("~off"):
        # "Bunyi: OFF" on the cashier screen: the Android app's background watcher asks for "vista~off" and has
        # nothing to ring for. (No PIN check: it learns nothing, and app 1.2 rings when a PIN is refused.)
        return {"success": True, "orders": [], "summary": {}}
    _check_pin(x_kds_pin, branch)
    _LAST_LOOK[branches.pick(branch)] = time.time()
    limit = max(1, min(limit, 300))
    conn = _db()
    try:
        day_start, day_end = db.myt_day_bounds_utc()  # today, Malaysia time
        branch = branches.pick(branch)
        where = ["o.branch = ?"]
        params: list = [branch]
        if view == "done":
            where.append(f"o.status IN ({','.join('?' * len(DONE_STATUSES))})")
            params += DONE_STATUSES
            where.append("o.created_at >= ? AND o.created_at < ?")
            params += [day_start, day_end]
            order_by = "o.updated_at DESC, o.id DESC"
        else:
            where.append(f"o.status IN ({','.join('?' * len(ACTIVE_STATUSES))})")
            params += ACTIVE_STATUSES
            # Ignore stale tickets older than 24h so the screen never clogs.
            where.append("o.created_at >= ?")
            params.append(db.utc_now_str(days=-1))
            order_by = "o.created_at ASC, o.id ASC"
        if table:
            where.append("o.table_number = ?")
            params.append(table)

        rows = conn.execute(
            f"""
            SELECT o.id, o.order_number, o.customer_name, o.order_type,
                   o.total_price, o.status, o.created_at, o.updated_at,
                   o.table_number, o.order_source
            FROM orders o
            WHERE {' AND '.join(where)}
            ORDER BY {order_by}
            LIMIT ?
            """,
            params + [limit],
        ).fetchall()

        items = _load_items(conn, [r["id"] for r in rows], branch)
        notes = _load_order_notes(conn, [r["id"] for r in rows])
        orders = []
        for idx, r in enumerate(rows, start=1):
            orders.append({
                "id": r["id"],
                "queue_no": idx if view != "done" else None,
                "display_no": display_no(r["id"]),
                "order_number": r["order_number"],
                "table_number": r["table_number"],
                "customer_name": r["customer_name"],
                "order_type": r["order_type"],
                "order_source": r["order_source"],
                "status": r["status"],
                "total": r["total_price"],
                "created_at": _utc_iso(r["created_at"]),
                "updated_at": _utc_iso(r["updated_at"]),
                "items": items.get(r["id"], []),
                "note": notes.get(r["id"]),
            })

        summary = conn.execute(
            """
            SELECT
              COUNT(*) AS orders_today,
              COALESCE(SUM(CASE WHEN status != 'cancelled' THEN total_price END), 0) AS sales_today,
              SUM(CASE WHEN status = 'pending' THEN 1 ELSE 0 END) AS new_count,
              SUM(CASE WHEN status = 'preparing' THEN 1 ELSE 0 END) AS preparing_count,
              SUM(CASE WHEN status = 'ready' THEN 1 ELSE 0 END) AS ready_count,
              SUM(CASE WHEN status = 'completed' THEN 1 ELSE 0 END) AS completed_count
            FROM orders
            WHERE created_at >= ? AND created_at < ? AND branch = ?
            """,
            (day_start, day_end, branch),
        ).fetchone()

        return {
            "view": view,
            "orders": orders,
            "summary": {k: (summary[k] or 0) for k in summary.keys()},
        }
    finally:
        conn.close()


class KdsStatusUpdate(BaseModel):
    status: str


@router.post("/api/kds/orders/{order_id}/status")
def kds_update_status(
    order_id: int,
    update: KdsStatusUpdate,
    x_kds_pin: Optional[str] = Header(default=None),
):
    status = update.status.strip().lower()
    conn = _db()
    try:
        row = conn.execute("SELECT branch FROM orders WHERE id = ?", (order_id,)).fetchone()
        _check_pin(x_kds_pin, row["branch"] if row else None)   # only that branch's staff
        if status not in ALLOWED_STATUSES:
            raise HTTPException(status_code=400, detail=f"Unknown status '{status}'")
        cur = conn.execute(
            "UPDATE orders SET status = ?, updated_at = CURRENT_TIMESTAMP WHERE id = ?",
            (status, order_id),
        )
        if cur.rowcount == 0:
            raise HTTPException(status_code=404, detail="Order not found")
        try:
            conn.execute(
                "INSERT INTO order_tracking (order_id, status, notes) VALUES (?, ?, ?)",
                (order_id, status, "dashboard"),
            )
        except sqlite3.OperationalError:
            pass  # order_tracking table not present (older DB)
        conn.commit()
        return {"success": True, "id": order_id, "status": status}
    finally:
        conn.close()


# ---------------------------------------------------------------- screens

@router.get("/board")
def serve_board():
    return FileResponse("static/board.html")


@router.get("/manager")
def serve_manager():
    return FileResponse("static/manager.html")


@router.get("/staff")
def serve_staff():
    return FileResponse("static/staff.html")


@router.get("/mula")
def serve_code_screen():
    """First screen of the Aisha Cashier app (restaurants that subscribe): asks for the restaurant code."""
    return FileResponse("static/mula.html")


@router.get("/pilih")
def serve_branch_picker():
    """Choose which restaurant branch this screen (or the Android app) belongs to."""
    return FileResponse("static/pilih.html")


@router.get("/rekod")
def serve_rekod():
    """What customers said to Aisha, what was written and what she answered (staff PIN)."""
    return FileResponse("static/rekod.html")


@router.get("/uji-dengar")
def serve_hearing_test():
    """Private test (staff PIN, linked from nowhere): one spoken order, heard by Chrome and by TinyASR.
    Asks Aisha what she would write (table CHECK) but never sends an order; the recordings stay on the phone."""
    return FileResponse("static/uji-dengar.html", headers={"X-Robots-Tag": "noindex", "Cache-Control": "no-cache"})


@router.get("/cashier")
def serve_cashier(branch: Optional[str] = None):
    """Tablet screen for cashier / waiter: voice orders to key into the POS.
    A subscriber shop's screen installs as an app under the shop's own name."""
    shop = branches.shop(branch) if branch else None
    if not shop:
        return FileResponse("static/cashier.html")
    import html
    from urllib.parse import quote
    name = html.escape(shop["name"], quote=True)
    with open("static/cashier.html", encoding="utf-8") as f:
        page = f.read()
    page = page.replace('href="/manifest/cashier.webmanifest"', f'href="/manifest/cashier.webmanifest?branch={quote(shop["code"])}"')
    page = page.replace("/static/icons/cashier-apple.png", "/static/icons/aisha-apple.png")
    page = page.replace("/static/icons/cashier-192.png", "/static/icons/aisha-192.png")
    page = page.replace('<meta name="apple-mobile-web-app-title" content="Cashier">',
                        f'<meta name="apple-mobile-web-app-title" content="{name}">')
    page = page.replace("<title>Khulafa Bistro — Order Suara ke POS</title>", f"<title>{name} — Order Suara ke POS</title>")
    return Response(page, media_type="text/html", headers={"Cache-Control": "no-cache"})


@router.get("/qr")
def serve_qr_sheet():
    """Printable QR codes for every table."""
    return FileResponse("static/qr.html")


@router.get("/status/{order_number}")
def serve_status(order_number: str):
    return FileResponse("static/status.html")


@router.get("/api/qr/{table}.svg")
def table_qr(table: str, request: Request, branch: Optional[str] = None):
    """QR code (SVG) pointing at a table's voice-order page, for /staff."""
    import io
    import re

    import qrcode
    import qrcode.image.svg

    if not valid_table(table):
        raise HTTPException(status_code=404, detail="Unknown table")
    b = branches.pick(branch)
    url = str(request.base_url).rstrip("/") + (f"/b/{b}" if b != branches.DEFAULT else "") + f"/table/{table}"
    if request.headers.get("x-forwarded-proto") == "https":
        url = url.replace("http://", "https://", 1)
    img = qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2)
    buf = io.BytesIO()
    img.save(buf)
    return Response(buf.getvalue(), media_type="image/svg+xml",
                    headers={"Cache-Control": "public, max-age=86400"})


@router.get("/api/board")
def board_orders(branch: Optional[str] = None):
    """Public TV board: only number, table and stage — no items, no prices."""
    conn = _db()
    try:
        rows = conn.execute(
            f"""
            SELECT id, table_number, status, created_at, updated_at
            FROM orders
            WHERE status IN ({','.join('?' * len(ACTIVE_STATUSES))})
              AND created_at >= ? AND branch = ?
            ORDER BY created_at ASC, id ASC
            """,
            list(ACTIVE_STATUSES) + [db.utc_now_str(hours=-6), branches.pick(branch)],
        ).fetchall()
        preparing, ready = [], []
        for r in rows:
            entry = {
                "id": r["id"],
                "display_no": display_no(r["id"]),
                "table_number": r["table_number"],
                "updated_at": _utc_iso(r["updated_at"]),
            }
            (ready if r["status"] == "ready" else preparing).append(entry)
        # Most recently ready first, so the newest call is at the top.
        ready.sort(key=lambda e: e["updated_at"] or "", reverse=True)
        return {"preparing": preparing, "ready": ready}
    finally:
        conn.close()


@router.get("/api/order-status/{order_number}")
def order_status(order_number: str):
    """Public status for the customer's own order (looked up by its long order number)."""
    conn = _db()
    try:
        r = conn.execute(
            "SELECT id, order_number, table_number, status, total_price, created_at, updated_at, branch "
            "FROM orders WHERE order_number = ?",
            (order_number,),
        ).fetchone()
        if not r:
            raise HTTPException(status_code=404, detail="Order not found")
        items = _load_items(conn, [r["id"]], r["branch"]).get(r["id"], [])
        return {
            "branch_name": branches.name(r["branch"]),
            "display_no": display_no(r["id"]),
            "order_number": r["order_number"],
            "table_number": r["table_number"],
            "status": r["status"],
            "total": r["total_price"],
            "created_at": _utc_iso(r["created_at"]),
            "updated_at": _utc_iso(r["updated_at"]),
            "items": [{"name": i["name"], "qty": i["qty"], "note": i["note"]} for i in items],
        }
    finally:
        conn.close()


def _parse_utc(ts):
    if not ts:
        return None
    from datetime import datetime, timezone
    ts = str(ts).replace("T", " ").rstrip("Z")
    try:
        return datetime.fromisoformat(ts[:19]).replace(tzinfo=timezone.utc)
    except ValueError:
        return None


@router.get("/api/manager/summary")
def manager_summary(date: Optional[str] = None, branch: Optional[str] = None,
                    x_kds_pin: Optional[str] = Header(default=None)):
    """Sales for one Malaysia day (YYYY-MM-DD, default today) plus the 7 days ending on it."""
    from datetime import date as date_cls, datetime, timedelta

    _check_pin(x_kds_pin, branch)
    try:
        day = date_cls.fromisoformat(date) if date else datetime.now(db.MYT).date()
    except ValueError:
        raise HTTPException(status_code=400, detail="date must be YYYY-MM-DD")

    start, end = db.myt_day_bounds_utc(day)
    week_start, _ = db.myt_day_bounds_utc(day - timedelta(days=6))
    conn = _db()
    try:
        week = conn.execute(
            "SELECT id, table_number, status, total_price, created_at FROM orders "
            "WHERE created_at >= ? AND created_at < ? AND branch = ?",
            (week_start, end, branches.pick(branch)),
        ).fetchall()

        def myt(ts):
            t = _parse_utc(ts)
            return t.astimezone(db.MYT) if t else None

        today = [r for r in week if start <= r["created_at"][:19] < end]
        sold = [r for r in today if r["status"] != "cancelled"]
        sales = round(sum(r["total_price"] or 0 for r in sold), 2)

        hourly = {h: {"hour": h, "orders": 0, "sales": 0.0} for h in range(24)}
        tables: dict = {}
        for r in sold:
            t = myt(r["created_at"])
            if t:
                hourly[t.hour]["orders"] += 1
                hourly[t.hour]["sales"] = round(hourly[t.hour]["sales"] + (r["total_price"] or 0), 2)
            key = r["table_number"] or "-"
            e = tables.setdefault(key, {"table": key, "orders": 0, "sales": 0.0})
            e["orders"] += 1
            e["sales"] = round(e["sales"] + (r["total_price"] or 0), 2)

        items = _load_items(conn, [r["id"] for r in sold], branch)
        top: dict = {}
        for lines in items.values():
            for i in lines:
                e = top.setdefault(i["name"], {"name": i["name"], "qty": 0, "sales": 0.0})
                e["qty"] += i["qty"] or 0
                e["sales"] = round(e["sales"] + (i["qty"] or 0) * (i["price"] or 0), 2)

        # Average minutes from order to "ready" (from the dashboard's status log).
        prep = []
        ids = [r["id"] for r in sold]
        if ids:
            marks = ",".join("?" * len(ids))
            ready_rows = conn.execute(
                f"SELECT order_id, MIN(timestamp) AS ready_at FROM order_tracking "
                f"WHERE status = 'ready' AND order_id IN ({marks}) GROUP BY order_id",
                ids,
            ).fetchall()
            created = {r["id"]: _parse_utc(r["created_at"]) for r in sold}
            for rr in ready_rows:
                a, b = created.get(rr["order_id"]), _parse_utc(rr["ready_at"])
                if a and b and b >= a:
                    prep.append((b - a).total_seconds() / 60)

        days = []
        for n in range(6, -1, -1):
            d = day - timedelta(days=n)
            s_, e_ = db.myt_day_bounds_utc(d)
            rows = [r for r in week if s_ <= r["created_at"][:19] < e_ and r["status"] != "cancelled"]
            days.append({
                "date": d.isoformat(),
                "orders": len(rows),
                "sales": round(sum(r["total_price"] or 0 for r in rows), 2),
            })

        return {
            "date": day.isoformat(),
            "totals": {
                "orders": len(sold),
                "cancelled": len(today) - len(sold),
                "sales": sales,
                "avg_order": round(sales / len(sold), 2) if sold else 0,
                "avg_prep_min": round(sum(prep) / len(prep), 1) if prep else None,
                "items_sold": sum(e["qty"] for e in top.values()),
            },
            "hourly": [hourly[h] for h in range(24)],
            "top_items": sorted(top.values(), key=lambda e: (-e["qty"], -e["sales"]))[:10],
            "tables": sorted(tables.values(), key=lambda e: -e["sales"]),
            "days": days,
        }
    finally:
        conn.close()
