# tests/test_kds_dashboard.py
"""Kitchen / manager dashboard: lists voice orders FIFO and moves them through statuses."""
import pytest
from unittest.mock import patch, MagicMock
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    import init_db
    init_db.init_database()
    import migrate_database
    try:
        migrate_database.migrate_database()
    except Exception:
        pass
    import migrate_add_tables
    migrate_add_tables.migrate()

    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req:
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app, raise_server_exceptions=True) as c:
            yield c


def _voice_order(client, table, items):
    with patch("main.send_message"):
        r = client.post("/api/voice/order", json={"table_number": table, "items": items})
    assert r.status_code == 200, r.text
    return r.json()["order_id"]


def _active(client, **params):
    r = client.get("/api/kds/orders", params={"view": "active", **params})
    assert r.status_code == 200, r.text
    return r.json()


def test_dashboard_page_served(client):
    r = client.get("/dashboard")
    assert r.status_code == 200
    assert "Khulafa Bistro" in r.text


def test_orders_listed_oldest_first_with_items(client):
    a = _voice_order(client, "T05", [{"name": "Teh Ais", "qty": 2, "price": 2.2, "modifiers": ["kurang manis"]}])
    b = _voice_order(client, "T07", [{"name": "Item Luar Menu", "qty": 1, "price": 4.0}])
    data = _active(client)
    ids = [o["id"] for o in data["orders"]]
    assert ids.index(a) < ids.index(b)  # FIFO
    oa = next(o for o in data["orders"] if o["id"] == a)
    assert oa["table_number"] == "T05"
    assert oa["items"][0]["name"] == "Teh Ais"
    assert oa["items"][0]["qty"] == 2
    assert oa["items"][0]["note"] == "kurang manis"
    assert oa["created_at"].endswith("Z")
    # unmatched menu item still shows its spoken name
    ob = next(o for o in data["orders"] if o["id"] == b)
    assert ob["items"][0]["name"] == "Item Luar Menu"


def test_table_filter(client):
    _voice_order(client, "T09", [{"name": "Milo", "qty": 1, "price": 2.8}])
    data = _active(client, table="T09")
    assert data["orders"] and all(o["table_number"] == "T09" for o in data["orders"])


def test_status_flow_moves_order_to_done(client):
    oid = _voice_order(client, "T11", [{"name": "Roti Canai", "qty": 3, "price": 1.5}])
    for st in ("preparing", "ready"):
        r = client.post(f"/api/kds/orders/{oid}/status", json={"status": st})
        assert r.status_code == 200
        o = next(o for o in _active(client)["orders"] if o["id"] == oid)
        assert o["status"] == st
    r = client.post(f"/api/kds/orders/{oid}/status", json={"status": "completed"})
    assert r.status_code == 200
    assert oid not in [o["id"] for o in _active(client)["orders"]]
    done = client.get("/api/kds/orders", params={"view": "done"}).json()
    assert oid in [o["id"] for o in done["orders"]]


def test_rejects_bad_status_and_missing_order(client):
    oid = _voice_order(client, "T12", [{"name": "Milo", "qty": 1, "price": 2.8}])
    assert client.post(f"/api/kds/orders/{oid}/status", json={"status": "eaten"}).status_code == 400
    assert client.post("/api/kds/orders/99999999/status", json={"status": "ready"}).status_code == 404


def test_pin_required_when_set(client, monkeypatch):
    monkeypatch.setenv("KDS_PIN", "1234")
    cfg = client.get("/api/kds/config").json()
    assert (cfg["tables"], cfg["pin_required"], cfg["branch"]) == (90, True, "bistro")
    assert client.get("/api/kds/orders").status_code == 401
    assert client.get("/api/kds/orders", headers={"X-KDS-PIN": "0000"}).status_code == 401
    assert client.get("/api/kds/orders", headers={"X-KDS-PIN": "1234"}).status_code == 200


def test_sound_off_gives_the_app_nothing_to_ring_for(client, monkeypatch):
    """29 Dec: "even bunyi off still hear sound". The Android app's own watcher rang while another app was open.
    With the button OFF the page tells it to watch "<shop>~off": no order, and no refused PIN to ring about."""
    order_id = _voice_order(client, "T07", [{"name": "Teh O", "quantity": 1, "price": 1.6}])
    assert order_id in [o["id"] for o in _active(client, branch="bistro")["orders"]]
    assert _active(client, branch="bistro~off")["orders"] == []
    monkeypatch.setenv("KDS_PIN", "2468")
    assert _active(client, branch="signature~off")["orders"] == []
    assert client.get("/api/kds/orders", params={"branch": "bistro"}).status_code == 401
