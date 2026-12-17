# tests/test_order_screens.py
"""TV board, customer order tracker, manager summary, staff links and table QR codes."""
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


def _order(client, table, items):
    with patch("main.send_message"):
        r = client.post("/api/voice/order", json={"table_number": table, "items": items})
    assert r.status_code == 200, r.text
    return r.json()


def _set(client, oid, status):
    r = client.post(f"/api/kds/orders/{oid}/status", json={"status": status})
    assert r.status_code == 200, r.text


@pytest.mark.parametrize("path", ["/board", "/manager", "/staff", "/status/ABC123"])
def test_pages_served(client, path):
    r = client.get(path)
    assert r.status_code == 200
    assert "<html" in r.text


def test_a_retried_order_is_saved_only_once(client):
    """Weak wifi: the phone sends the same order again with the same key."""
    body = {"table_number": "T07", "items": [{"name": "Teh Ais", "qty": 2, "price": 2.2}], "client_key": "abc123-xyz"}
    with patch("main.send_message") as tg, patch("main.CASHIER_CHAT_ID", "111"), patch("main.OWNER_CHAT_ID", ""):
        first = client.post("/api/voice/order", json=body).json()
        again = client.post("/api/voice/order", json=body).json()
        other_phone = client.post("/api/voice/order", json=dict(body, client_key="def456-xyz")).json()
        no_key = client.post("/api/voice/order", json={k: v for k, v in body.items() if k != "client_key"}).json()
    assert first["status"] == again["status"] == "sent"
    assert again["order_id"] == first["order_id"] and again["duplicate"] is True
    assert other_phone["order_id"] != first["order_id"]            # a second phone at the table is a real order
    assert no_key["order_id"] not in (first["order_id"], other_phone["order_id"])
    assert tg.call_count == 3                                      # the repeat did not message the cashier again


def test_customer_words_cannot_break_the_telegram_message(client):
    with patch("main.send_message") as tg, patch("main.CASHIER_CHAT_ID", "111"), patch("main.OWNER_CHAT_ID", ""):
        r = client.post("/api/voice/order", json={
            "table_number": "T08", "order_note": "bil asing <b> & cepat",
            "items": [{"name": "Teh Ais", "qty": 1, "price": 2.2, "modifiers": ["gula < sikit & ais"]}]})
    assert r.json()["status"] == "sent"
    text = tg.call_args_list[0].args[1]
    assert "gula &lt; sikit &amp; ais" in text and "bil asing &lt;b&gt; &amp; cepat" in text


def test_voice_order_returns_display_no(client):
    o = _order(client, "T03", [{"name": "Teh Ais", "qty": 1, "price": 2.2}])
    assert o["display_no"] == f"{o['order_id'] % 1000:03d}"


def test_board_shows_preparing_and_ready_without_details(client):
    a = _order(client, "T02", [{"name": "Milo", "qty": 1, "price": 2.8}])
    b = _order(client, "T04", [{"name": "Roti Canai", "qty": 2, "price": 1.5}])
    _set(client, b["order_id"], "preparing")
    _set(client, b["order_id"], "ready")

    data = client.get("/api/board").json()
    prep = {e["id"]: e for e in data["preparing"]}
    ready = {e["id"]: e for e in data["ready"]}
    assert a["order_id"] in prep and b["order_id"] in ready
    assert ready[b["order_id"]]["display_no"] == b["display_no"]
    assert ready[b["order_id"]]["table_number"] == "T04"
    # public screen: no prices or items
    assert set(prep[a["order_id"]]) == {"id", "display_no", "table_number", "updated_at"}

    _set(client, b["order_id"], "completed")
    data = client.get("/api/board").json()
    assert b["order_id"] not in [e["id"] for e in data["ready"] + data["preparing"]]


def test_order_status_tracks_progress(client):
    o = _order(client, "T06", [{"name": "Nasi Lemak", "qty": 1, "price": 6.0, "modifiers": ["tak pedas"]}])
    url = f"/api/order-status/{o['order_number']}"
    s = client.get(url).json()
    assert s["status"] == "pending"
    assert s["display_no"] == o["display_no"]
    assert s["table_number"] == "T06"
    assert s["items"][0]["name"] == "Nasi Lemak"
    assert s["items"][0]["note"] == "tak pedas"

    _set(client, o["order_id"], "preparing")
    assert client.get(url).json()["status"] == "preparing"


def test_order_status_unknown_is_404(client):
    assert client.get("/api/order-status/NOPE-0000").status_code == 404


def test_manager_summary_counts_sales(client):
    before = client.get("/api/manager/summary").json()
    o = _order(client, "T08", [{"name": "Kopi O", "qty": 3, "price": 2.0}])
    c = _order(client, "T08", [{"name": "Kopi O", "qty": 1, "price": 2.0}])
    _set(client, o["order_id"], "preparing")
    _set(client, o["order_id"], "ready")
    _set(client, c["order_id"], "cancelled")

    d = client.get("/api/manager/summary").json()
    t = d["totals"]
    assert t["orders"] == before["totals"]["orders"] + 1
    assert t["cancelled"] == before["totals"]["cancelled"] + 1
    assert t["sales"] == pytest.approx(before["totals"]["sales"] + 5.1)  # server uses the POS price (Kopi O 1.70), not the price the page sent
    assert t["avg_prep_min"] is not None
    assert len(d["hourly"]) == 24 and len(d["days"]) == 7
    assert d["days"][-1]["date"] == d["date"]
    assert sum(h["orders"] for h in d["hourly"]) == t["orders"]
    kopi = next(i for i in d["top_items"] if i["name"] == "Kopi O")
    assert kopi["qty"] >= 3
    assert any(r["table"] == "T08" for r in d["tables"])


def test_manager_summary_bad_date(client):
    assert client.get("/api/manager/summary", params={"date": "13-12-2026"}).status_code == 400


def test_manager_summary_requires_pin_when_set(client, monkeypatch):
    monkeypatch.setenv("KDS_PIN", "4321")
    assert client.get("/api/manager/summary").status_code == 401
    r = client.get("/api/manager/summary", headers={"X-KDS-PIN": "4321"})
    assert r.status_code == 200
    # the TV board and the customer tracker stay public
    assert client.get("/api/board").status_code == 200


def test_table_qr_svg(client):
    r = client.get("/api/qr/T05.svg")
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("image/svg+xml")
    assert b"<svg" in r.content
    assert client.get("/api/qr/evil.svg").status_code == 404


# ---- cashier tablet, 90 tables, POS price list ---------------------------

def test_tables_1_to_90_and_qr():
    from fastapi.testclient import TestClient
    import main
    c = TestClient(main.app)
    assert c.get("/table/T01").status_code == 200
    assert c.get("/table/T90").status_code == 200
    assert c.get("/table/T91").status_code == 404
    assert c.get("/table/T00").status_code == 404
    assert c.get("/api/qr/T90.svg").status_code == 200
    assert c.get("/api/qr/T91.svg").status_code == 404
    assert c.get("/cashier").status_code == 200
    assert c.get("/qr").status_code == 200
    assert c.get("/api/kds/config").json()["tables"] == 90


def test_menu_follows_pos_price_list():
    import json
    from pathlib import Path
    from order_engine import MENU
    pos = json.loads((Path(__file__).parent.parent / "menu_pos.json").read_text())["items"]
    assert len(pos) > 500 and len(MENU) >= len(pos)
    for key, row in pos.items():
        key = key[:-5] + " basah" if key.endswith(" basa") else key.replace(" kua ", " kuah ")   # display spelling
        assert MENU[key]["price"] == row["price"] > 0
        assert MENU[key]["pos_name"] == row["pos_name"]
    assert MENU["roti canai"]["price"] == 1.70
    assert MENU["teh o ais"]["pos_name"] == "Teh O Ais" and MENU["teh o ais"]["price"] == 2.20      # at the table
    assert MENU["teh o ais"]["takeaway_pos_name"] == "Teh O Ais ( T )" and MENU["teh o ais"]["takeaway_price"] == 2.50
