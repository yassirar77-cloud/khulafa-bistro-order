# tests/test_shops.py
"""Restaurants that subscribe to Aisha: made through the admin API, each with its own menu, tables, PIN and
paid-until day. They work like a branch, never see each other, and never turn into a Khulafa branch."""
from datetime import date, timedelta
from unittest.mock import patch, MagicMock

import json

import pytest
from fastapi.testclient import TestClient

import branches
import shops

KEY = {"X-Admin-Key": "test-admin-key"}
MENU = [
    {"name": "Nasi Lemak Ayam", "price": 9.5, "category": "rice"},
    {"name": "Kopi O Kaw", "price": "2.80", "category": "drink"},
    {"name": "Burger Wagyu Special", "price": 25, "category": "something else"},
    {"name": "", "price": 3},                                   # no name: left out
    {"name": "Air Percuma", "price": 0},                        # no price: left out
    {"name": "kopi o kaw", "price": 9},                         # the same name twice: the first stays
]
NEXT_MONTH = (date.today() + timedelta(days=30)).isoformat()
LONG_AGO = (date.today() - timedelta(days=30)).isoformat()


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
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req, patch("main.send_message") as sent, \
            patch.dict("os.environ", {"SHOPS_ADMIN_KEY": "test-admin-key", "KDS_PIN": "", "KDS_MASTER_PIN": ""}):
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app) as c:
            c.sent = sent
            yield c


def new_shop(client, name="Warung Mak Teh", **more):
    r = client.post("/api/admin/shops", headers=KEY,
                    json={"name": name, "tables": 12, "email": "owner@example.com", "paid_until": NEXT_MONTH, **more})
    assert r.status_code == 200, r.text
    return r.json()


def test_admin_needs_the_key(client):
    assert client.get("/api/admin/shops").status_code == 401
    assert client.post("/api/admin/shops", headers={"X-Admin-Key": "wrong"}, json={"name": "X Y"}).status_code == 401
    with patch.dict("os.environ", {"SHOPS_ADMIN_KEY": ""}):
        assert client.get("/api/admin/shops", headers=KEY).status_code == 503          # switched off without a key


def test_a_new_shop_waits_for_its_menu(client):
    s = new_shop(client)
    code = s["code"]
    assert len(code) == 6 and len(s["pin"]) == 6 and s["tables"] == 12 and not s["active"]
    assert s["links"]["cashier"].endswith(f"/cashier?branch={code}")
    assert branches.pick(code) == code and not branches.ready(code) and not branches.open_for_orders(code)
    page = client.get(f"/b/{code}/table/T01")
    assert page.status_code == 503 and "Warung Mak Teh" in page.text                   # a clear page, not Khulafa's Aisha
    chat = client.post("/api/voice/chat", json={"message": "teh", "order": [], "state": {}, "table_number": "T01", "branch": code})
    assert chat.status_code == 403
    order = client.post("/api/voice/order", json={"table_number": "T01", "branch": code,
                                                  "items": [{"name": "teh", "qty": 1, "price": 2}]}).json()
    assert order["status"] == "error"                                                  # never lands in Khulafa Bistro


def test_shop_with_menu_takes_orders_on_its_own_screen(client):
    s = new_shop(client, "Kafe Seri Pagi", items=MENU)
    code, pin = s["code"], s["pin"]
    assert s["active"] and s["items_count"] == 3
    e = branches.engine(code)
    assert set(e.MENU) == {"nasi lemak ayam", "kopi o kaw", "burger wagyu special"}    # nothing from Khulafa's menu
    assert e.MENU["kopi o kaw"]["price"] == 2.8 and e.MENU["burger wagyu special"]["category"] == "other"
    assert "Kafe Seri Pagi" in e.brain.SYSTEM and "Khulafa Bistro" not in e.brain.SYSTEM
    assert e.brain.MENU is e.MENU and e.waiter._menu() is e.MENU

    assert client.get(f"/b/{code}/table/T12").status_code == 200
    assert client.get(f"/b/{code}/table/T13").status_code == 404                       # it has 12 tables

    answer = {"intent": "order", "ops": [{"op": "add", "item": "burger wagyu special", "qty": 2, "notes": []}], "unmatched": []}
    with patch.object(e.brain, "understand", return_value=answer):
        r = client.post("/api/voice/chat", json={"message": "burger wagyu special dua", "order": [], "state": {},
                                                 "table_number": "T03", "branch": code}).json()
    assert [(i["name"].lower(), i["qty"], i["price"]) for i in r["order"]] == [("burger wagyu special", 2, 25)]

    client.sent.reset_mock()
    o = client.post("/api/voice/order", json={"table_number": "T03", "branch": code,
                                              "items": [{"name": "Burger Wagyu Special", "qty": 2, "price": 1}]}).json()
    assert o["status"] == "sent" and o["branch"] == code and o["total"] == 50          # the shop's price, not the phone's
    assert not client.sent.called                                                      # Khulafa's Telegram is never told

    assert client.get(f"/api/kds/orders?branch={code}").status_code == 401             # its own PIN, always
    mine = client.get(f"/api/kds/orders?branch={code}", headers={"X-KDS-PIN": pin}).json()
    assert [x["table_number"] for x in mine["orders"]] == ["T03"]
    bistro = client.get("/api/kds/orders").json()
    assert all(x["order_number"] != o["order_number"] for x in bistro["orders"])

    cfg = client.get(f"/api/kds/config?branch={code}").json()
    assert cfg["branch_name"] == "Kafe Seri Pagi" and cfg["table_runs"] == "1-12" and cfg["pin_required"] and cfg["active"]


def test_shops_do_not_see_each_other(client):
    a, b = new_shop(client, "Restoran Satu", items=MENU), new_shop(client, "Restoran Dua", items=MENU)
    everyone = client.get("/api/branches").json()["branches"]
    assert {x["id"] for x in everyone} == set(branches.BRANCHES)                       # only the Khulafa branches
    mine = client.get(f"/api/branches?me={a['code']}").json()["branches"]
    assert [x["id"] for x in mine] == [a["code"]]                                      # itself, and nobody else
    assert "khulafa" not in client.get(f"/api/branches?me={a['code']}").text.lower()
    assert client.get(f"/api/kds/orders?branch={a['code']}", headers={"X-KDS-PIN": b["pin"]}).status_code == 401


def test_changed_menu_reaches_aisha(client):
    s = new_shop(client, "Kedai Tukar Menu", items=MENU)
    code = s["code"]
    assert "roti bakar" not in branches.engine(code).MENU
    r = client.put(f"/api/admin/shops/{code}", headers=KEY,
                   json={"items": [{"name": "Roti Bakar", "price": 3.5, "category": "bread"}]})
    assert r.status_code == 200 and r.json()["items"] == [{"name": "Roti Bakar", "price": 3.5, "category": "bread"}]
    assert set(branches.engine(code).MENU) == {"roti bakar"}
    assert client.put(f"/api/admin/shops/{code}", headers=KEY, json={"items": [{"name": "x"}]}).status_code == 422
    assert set(branches.engine(code).MENU) == {"roti bakar"}                           # a bad menu changes nothing


def test_unpaid_or_paused_shop_stops_but_keeps_its_name(client):
    s = new_shop(client, "Kedai Lupa Bayar", items=MENU)
    code = s["code"]
    for change in ({"paid_until": LONG_AGO}, {"paid_until": NEXT_MONTH, "paused": True}):
        assert not client.put(f"/api/admin/shops/{code}", headers=KEY, json=change).json()["active"]
        assert client.get(f"/b/{code}/table/T01").status_code == 503
        assert branches.pick(code) == code                                              # never becomes Khulafa Bistro
        me = [x for x in client.get(f"/api/branches?me={code}").json()["branches"] if x["id"] == code][0]
        assert me["ready"] and not me["active"] and me["name"] == "Kedai Lupa Bayar"
    back = client.put(f"/api/admin/shops/{code}", headers=KEY, json={"paused": False}).json()
    assert back["active"] and client.get(f"/b/{code}/table/T01").status_code == 200


def test_days_of_grace_after_paid_until():
    shop = {"paused": False, "items": {"x": {}}, "paid_until": (date.today() - timedelta(days=1)).isoformat()}
    assert shops.active(shop)
    shop["paid_until"] = (date.today() - timedelta(days=shops.GRACE_DAYS + 2)).isoformat()
    assert not shops.active(shop)


def test_same_subscription_twice_is_one_shop(client):
    a = new_shop(client, "Kedai Sekali", ref="sub-123")
    b = new_shop(client, "Kedai Sekali", ref="sub-123")
    assert a["code"] == b["code"]


def test_the_khulafa_branches_are_unchanged(client):
    assert branches.pick(None) == branches.pick("nope") == "bistro"
    assert branches.open_for_orders(None) and branches.open_for_orders("nope") and branches.open_for_orders("vista")
    assert not branches.is_shop("vista") and branches.chat_ids("bistro") is None


def test_on_postgres_a_new_shop_is_not_asked_for_an_id_column():
    """Production runs on Postgres, where db.translate() adds "RETURNING id" to an INSERT.
    The shops table has no id (its key is the code), so that made every new shop fail."""
    import db
    import inspect
    import shops

    insert = next(line for line in inspect.getsource(shops.create).splitlines() if "INSERT INTO shops" in line)
    sql, wants_id = db.translate(insert.strip().strip('"'), True)
    assert "RETURNING" not in sql.upper() and wants_id is False


def test_a_shops_cashier_screen_installs_under_the_shops_own_name(client):
    """The Android file is one app for everyone ("Khulafa Cashier"); installed from the
    browser, a shop's cashier screen is an app called by the shop's name that opens that shop."""
    shop = client.post("/api/admin/shops", json={"name": "Restoran <Ali> & Co", "tables": 5}, headers=KEY).json()
    code = shop["code"]
    assert shop["links"]["install"].endswith(f"/cashier?branch={code}&install=1")

    m = client.get(f"/manifest/cashier.webmanifest?branch={code}").json()
    assert m["name"] == "Restoran <Ali> & Co" and m["short_name"] == "Restoran <Ali> & Co"
    assert m["start_url"] == f"/cashier?branch={code}&app=cashier" and m["id"] == f"/app/cashier/{code}"
    assert m["display"] == "standalone" and all("aisha-" in i["src"] for i in m["icons"])

    page = client.get(f"/cashier?branch={code}").text
    assert f'href="/manifest/cashier.webmanifest?branch={code}"' in page
    assert "<title>Restoran &lt;Ali&gt; &amp; Co — Order Suara ke POS</title>" in page and "<Ali>" not in page
    assert "icons/aisha-192.png" in page and "icons/cashier-" not in page

    # Khulafa's own branches and unknown codes keep the Khulafa app.
    for q in ("", "?branch=vista", "?branch=nosuch"):
        assert client.get(f"/manifest/cashier.webmanifest{q}").json()["name"] == "Khulafa Cashier"
        assert 'href="/manifest/cashier.webmanifest"' in client.get(f"/cashier{q}").text


def test_a_subscriber_never_meets_khulafa(client):
    """Restaurants that subscribe have their own Android app (Aisha Cashier) and their own first
    screen, which asks for the restaurant code. Khulafa's branch picker lists Khulafa only."""
    shop = client.post("/api/admin/shops", json={"name": "Kedai Separate", "tables": 3}, headers=KEY).json()
    assert shop["links"]["apk"].endswith("/download/aisha-cashier.apk")
    assert "khulafa" not in json.dumps(shop["links"]).lower()

    apk = client.get("/download/aisha-cashier.apk")
    assert apk.status_code == 200 and apk.content[:2] == b"PK"
    assert b"Aisha Cashier" in apk.content or len(apk.content) > 10000

    start = client.get("/mula")
    assert start.status_code == 200 and "khulafa" not in start.text.lower() and "kod restoran" in start.text.lower()
    assert "kod restoran" not in client.get("/pilih").text.lower()        # Khulafa's picker: branches only
    assert "khulafa" not in json.dumps(client.get(f"/manifest/cashier.webmanifest?branch={shop['code']}").json()).lower()


def test_links_sent_to_a_subscriber_use_the_public_address(client, monkeypatch):
    """PUBLIC_URL (https://aisha.binaapp.my in production) is the only address a subscriber is given."""
    monkeypatch.setenv("PUBLIC_URL", "https://aisha.example.my/")
    shop = client.post("/api/admin/shops", json={"name": "Kedai Alamat", "tables": 2}, headers=KEY).json()
    assert shop["links"] and all(v.startswith("https://aisha.example.my/") for v in shop["links"].values())


def test_a_shops_table_page_names_only_that_shop(client):
    shop = new_shop(client, "Kedai Mak's <Kopi>", items=MENU)
    page = client.get(f"/b/{shop['code']}/table/T01")
    assert page.status_code == 200 and "khulafa" not in page.text.lower()
    assert "<title>Aisha – Kedai Mak&#x27;s &lt;Kopi&gt;</title>" in page.text
    assert "khulafa bistro" in client.get("/table/T01").text.lower()                   # the original page is unchanged
