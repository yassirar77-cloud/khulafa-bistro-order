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
import sqlite3
from typing import Optional

from fastapi import APIRouter, Header, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel

router = APIRouter()

DB_PATH = "khulafa_bistro.db"

ACTIVE_STATUSES = ("pending", "preparing", "ready")
DONE_STATUSES = ("completed", "cancelled")
ALLOWED_STATUSES = set(ACTIVE_STATUSES) | set(DONE_STATUSES)


def _db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


def _check_pin(pin: Optional[str]) -> None:
    expected = os.environ.get("KDS_PIN", "")
    if expected and pin != expected:
        raise HTTPException(status_code=401, detail="Wrong or missing PIN")


def _utc_iso(ts: Optional[str]) -> Optional[str]:
    """SQLite CURRENT_TIMESTAMP is UTC 'YYYY-MM-DD HH:MM:SS'; mark it as UTC."""
    if not ts:
        return None
    return ts.replace(" ", "T") + ("" if ts.endswith("Z") else "Z")


def _order_columns(conn) -> set:
    return {r["name"] for r in conn.execute("PRAGMA table_info(orders)")}


def _item_columns(conn) -> set:
    return {r["name"] for r in conn.execute("PRAGMA table_info(order_items)")}


def _load_items(conn, order_ids):
    if not order_ids:
        return {}
    has_name = "item_name" in _item_columns(conn)
    name_expr = "COALESCE(oi.item_name, m.name, '?')" if has_name else "COALESCE(m.name, '?')"
    marks = ",".join("?" * len(order_ids))
    rows = conn.execute(
        f"""
        SELECT oi.order_id, {name_expr} AS name, oi.quantity, oi.price, oi.note,
               m.category
        FROM order_items oi
        LEFT JOIN menu_items m ON m.id = oi.menu_item_id
        WHERE oi.order_id IN ({marks})
        ORDER BY oi.id
        """,
        list(order_ids),
    ).fetchall()
    out: dict = {}
    for r in rows:
        out.setdefault(r["order_id"], []).append({
            "name": r["name"],
            "qty": r["quantity"],
            "price": r["price"],
            "note": r["note"],
            "category": r["category"],
        })
    return out


@router.get("/dashboard")
def serve_dashboard():
    return FileResponse("static/dashboard.html")


@router.get("/api/kds/config")
def kds_config():
    """Tells the page whether a PIN is needed (never reveals the PIN)."""
    return {"pin_required": bool(os.environ.get("KDS_PIN", ""))}


@router.get("/api/kds/orders")
def kds_orders(
    view: str = "active",
    table: Optional[str] = None,
    limit: int = 100,
    x_kds_pin: Optional[str] = Header(default=None),
):
    """
    view=active -> NEW / PREPARING / READY, oldest first (FIFO queue)
    view=done   -> completed / cancelled today, newest first
    """
    _check_pin(x_kds_pin)
    limit = max(1, min(limit, 300))
    conn = _db()
    try:
        cols = _order_columns(conn)
        table_col = "o.table_number" if "table_number" in cols else "NULL"
        source_col = "o.order_source" if "order_source" in cols else "NULL"

        where = []
        params: list = []
        if view == "done":
            where.append(f"o.status IN ({','.join('?' * len(DONE_STATUSES))})")
            params += DONE_STATUSES
            where.append("date(o.created_at) = date('now')")
            order_by = "o.updated_at DESC, o.id DESC"
        else:
            where.append(f"o.status IN ({','.join('?' * len(ACTIVE_STATUSES))})")
            params += ACTIVE_STATUSES
            # Ignore stale tickets older than 24h so the screen never clogs.
            where.append("o.created_at >= datetime('now', '-1 day')")
            order_by = "o.created_at ASC, o.id ASC"
        if table and "table_number" in cols:
            where.append("o.table_number = ?")
            params.append(table)

        rows = conn.execute(
            f"""
            SELECT o.id, o.order_number, o.customer_name, o.order_type,
                   o.total_price, o.status, o.created_at, o.updated_at,
                   {table_col} AS table_number, {source_col} AS order_source
            FROM orders o
            WHERE {' AND '.join(where)}
            ORDER BY {order_by}
            LIMIT ?
            """,
            params + [limit],
        ).fetchall()

        items = _load_items(conn, [r["id"] for r in rows])
        orders = []
        for idx, r in enumerate(rows, start=1):
            orders.append({
                "id": r["id"],
                "queue_no": idx if view != "done" else None,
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
            WHERE date(created_at) = date('now')
            """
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
    _check_pin(x_kds_pin)
    status = update.status.strip().lower()
    if status not in ALLOWED_STATUSES:
        raise HTTPException(status_code=400, detail=f"Unknown status '{status}'")
    conn = _db()
    try:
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
