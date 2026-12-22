# tests/test_branches.py
"""Several restaurant branches on one server: own menu, own prices, own orders."""
import json
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

import branches

OTHERS = ["vista", "sek6", "jakel"]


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
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req, patch("main.send_message") as sent:
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app) as c:
            c.sent = sent
            yield c


@pytest.mark.parametrize("b", OTHERS)
def test_each_branch_has_its_own_menu(b):
    e = branches.engine(b)
    items = json.load(open(branches.BRANCHES[b]["menu"]))["items"]
    assert set(e.MENU) == set(items)                       # nothing from another branch's menu
    assert e.brain.MENU is e.MENU and e.waiter._menu() is e.MENU
    assert branches.BRANCHES[b]["name"] in e.brain.SYSTEM
    for k, row in items.items():
        assert e.MENU[k]["price"] == row["price"]


def test_the_original_branch_is_unchanged():
    import brain, order_engine, waiter
    e = branches.engine("bistro")
    assert e.brain is brain and e.waiter is waiter and e.MENU is order_engine.MENU
    assert branches.pick(None) == branches.pick("nope") == "bistro"


def test_branch_aisha_uses_that_menu(client):
    e = branches.engine("jakel")
    only_jakel = next(k for k in e.MENU if k not in branches.engine("bistro").MENU)
    answer = {"intent": "order", "ops": [{"op": "add", "item": only_jakel, "qty": 1, "notes": []}], "unmatched": []}
    with patch.object(e.brain, "understand", return_value=answer):
        r = client.post("/api/voice/chat", json={"message": only_jakel, "order": [], "state": {},
                                                 "table_number": "T03", "branch": "jakel"}).json()
    assert [i["name"].lower() for i in r["order"]] == [only_jakel]
    assert r["order"][0]["price"] == e.MENU[only_jakel]["price"]


def test_orders_stay_in_their_branch(client):
    def order(b, table):
        return client.post("/api/voice/order", json={"table_number": table, "branch": b,
                                                     "items": [{"name": "Roti Canai", "qty": 2, "modifiers": []}]}).json()
    v = order("vista", "T11")
    j = order("jakel", "T12")
    o = order(None, "T13")
    assert (v["branch"], j["branch"], o["branch"]) == ("vista", "jakel", "bistro")
    assert v["total"] == 2 * branches.engine("vista").MENU["roti canai"]["price"]
    ids = lambda b: {x["id"] for x in client.get(f"/api/kds/orders?limit=300&branch={b}").json()["orders"]}
    assert v["order_id"] in ids("vista") and v["order_id"] not in ids("jakel") | ids("bistro")
    assert o["order_id"] in ids("bistro") and o["order_id"] not in ids("vista")
    board = client.get("/api/board?branch=jakel").json()
    assert {x["id"] for x in board["preparing"] + board["ready"]} <= ids("jakel")
    summary = client.get("/api/manager/summary?branch=vista")
    assert summary.status_code == 200


def test_another_branch_never_goes_to_the_bistro_telegram(client, monkeypatch):
    import main
    monkeypatch.setattr(main, "CASHIER_CHAT_ID", "111")
    client.sent.reset_mock()
    client.post("/api/voice/order", json={"table_number": "T01", "branch": "sek6",
                                          "items": [{"name": "Teh Tarik", "qty": 1}]})
    assert not client.sent.called
    monkeypatch.setenv("TELEGRAM_CHAT_SEK6", "222")
    client.post("/api/voice/order", json={"table_number": "T01", "branch": "sek6",
                                          "items": [{"name": "Teh Tarik", "qty": 1}]})
    assert client.sent.call_args[0][0] == "222" and "Sharfuddin" in client.sent.call_args[0][1]


def test_branch_pages_and_qr(client):
    assert client.get("/b/vista/table/T05").status_code == 200
    assert client.get("/b/nope/table/T05").status_code == 404
    assert client.get("/b/vista/table/T99").status_code == 404
    assert client.get("/pilih").status_code == 200
    assert [b["id"] for b in client.get("/api/branches").json()["branches"]] == ["bistro", "vista", "sek6", "jakel", "signature"]
    assert client.get("/api/kds/config?branch=jakel").json()["branch_name"] == "Nasi Kandar Khulafa Sek 7"
    for page in ["cashier", "dashboard", "board", "manager", "qr", "staff"]:
        assert "/static/branch.js" in open(f"static/{page}.html").read()


def test_each_branch_has_its_own_pin(client, monkeypatch):
    monkeypatch.setenv("KDS_PIN", "1111")
    monkeypatch.setenv("KDS_PIN_VISTA", "2222")
    monkeypatch.setenv("KDS_MASTER_PIN", "9999")
    get = lambda b, pin: client.get(f"/api/kds/orders?branch={b}", headers={"X-KDS-PIN": pin}).status_code
    assert get("vista", "2222") == 200 and get("vista", "1111") == 401
    assert get("bistro", "1111") == 200 and get("bistro", "2222") == 401
    assert get("jakel", "1111") == 200                 # no PIN of its own yet: the shared one
    assert get("vista", "9999") == get("bistro", "9999") == 200
    v = client.post("/api/voice/order", json={"table_number": "T02", "branch": "vista",
                                              "items": [{"name": "Teh Tarik", "qty": 1}]}).json()
    upd = lambda pin: client.post(f"/api/kds/orders/{v['order_id']}/status", json={"status": "preparing"},
                                  headers={"X-KDS-PIN": pin}).status_code
    assert upd("1111") == 401 and upd("2222") == 200    # another branch's PIN cannot touch it
    assert client.get("/api/manager/summary?branch=vista", headers={"X-KDS-PIN": "1111"}).status_code == 401


def test_each_shop_prints_its_own_tables(client):
    want = {"vista": (13, 37), "jakel": (1, 23), "sek6": (17, 51), "bistro": (1, 90)}
    for b, (a, z) in want.items():
        cfg = client.get(f"/api/kds/config?branch={b}").json()
        assert (cfg["table_from"], cfg["table_to"]) == (a, z)
    import io, qrcode, qrcode.image.svg
    def svg(url):
        buf = io.BytesIO(); qrcode.make(url, image_factory=qrcode.image.svg.SvgPathImage, border=2).save(buf); return buf.getvalue()
    got = client.get("/api/qr/T13.svg?branch=vista", headers={"host": "shop.example", "x-forwarded-proto": "https"}).content
    assert got == svg("https://shop.example/b/vista/table/T13")
    assert client.get("/api/qr/T13.svg", headers={"host": "shop.example", "x-forwarded-proto": "https"}).content == svg("https://shop.example/table/T13")
