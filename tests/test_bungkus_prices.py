"""A drink taken away ("bungkus") has its own POS button and price: "Teh ( T )" RM2.80 against "Teh" RM2.00 at
the table. The prices come from the "MINUM(T)" entries of each shop's myPos reports. Food has no such price."""
import json
import re
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import branches

SHOPS = ["bistro", "vista", "sek6", "jakel"]
FILES = {"bistro": "menu_pos.json", "vista": "menus/vista.json", "sek6": "menus/sek6.json", "jakel": "menus/jakel.json"}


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


def price(shop, name, mods=(), note=""):
    return branches.engine(shop).order_engine.line_price(name, list(mods), note)


# ── the price list ──

@pytest.mark.parametrize("shop", SHOPS)
def test_only_drinks_have_a_takeaway_price_and_it_is_always_dearer(shop):
    items = json.loads(Path(FILES[shop]).read_text(encoding="utf-8"))["items"]
    with_price = {k: v for k, v in items.items() if "takeaway_price" in v}
    assert len(with_price) >= 20
    for name, row in with_price.items():
        assert row["category"] == "drink", name
        assert 0 < row["takeaway_price"] - row["price"] <= 1.5, name
        assert re.search(r"\(\s*t\s*\)", row["takeaway_pos_name"], re.I), name          # the POS's own "( T )" button
        assert not re.search(r"\(\s*t\s*\)", row["pos_name"], re.I), name


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("name,table,bungkus", [
    ("teh tarik", 2.00, 2.80), ("teh o", 1.70, 2.50), ("kopi o", 1.70, 2.50), ("milo", 3.10, 4.10),
    ("nescafe", 3.10, 4.10), ("teh halia", 2.30, 3.30), ("ais kosong", 0.30, 0.50),
])
def test_the_prices_the_pos_reports_show(shop, name, table, bungkus):
    assert price(shop, name)["price"] == table
    assert price(shop, name, ["bungkus"])["price"] == bungkus


# ── when it is charged ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("mods,note", [
    (["bungkus"], ""), (["Bungkus"], ""), (["tapau"], ""), (["kurang manis", "bungkus"], ""), (["ikat tepi"], ""),
    (["take away"], ""), (["takeaway"], ""), (["bawa balik"], ""), ([], "semua bungkus"), ([], "tapau semua"),
    ([], "cepat sikit; semua bungkus"),
])
def test_a_drink_to_take_away_costs_its_takeaway_price(shop, mods, note):
    got = price(shop, "teh tarik", mods, note)
    assert got["takeaway"] and got["price"] == 2.80 and "( T )" in got["pos_name"]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("mods,note", [
    ([], ""), (["kurang manis"], ""), (["tak nak bungkus"], ""), (["tak jadi bungkus"], ""), ([], "makan sini"),
    ([], "cepat sikit"), (["panas"], "kerusi budak"),
])
def test_a_drink_at_the_table_costs_the_table_price(shop, mods, note):
    got = price(shop, "teh tarik", mods, note)
    assert not got["takeaway"] and got["price"] == 2.00


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("food", ["roti canai", "nasi goreng ayam", "maggi goreng"])
def test_food_costs_the_same_packed_or_not(shop, food):
    menu = branches.engine(shop).MENU
    name = food if food in menu else next(n for n in menu if n.startswith(food))
    assert price(shop, name, ["bungkus"], "semua bungkus")["price"] == price(shop, name)["price"] == menu[name]["price"]


@pytest.mark.parametrize("shop", SHOPS)
def test_no_table_price_was_changed_by_adding_takeaway_prices(shop):
    """The table price of every item is still the one that was live before."""
    import subprocess
    before = json.loads(subprocess.run(["git", "show", "0e24335:" + FILES[shop]], capture_output=True, text=True,
                                       check=True).stdout)["items"]
    now = json.loads(Path(FILES[shop]).read_text(encoding="utf-8"))["items"]
    assert set(before) == set(now)
    assert all(now[k]["price"] == before[k]["price"] and now[k]["pos_name"] == before[k]["pos_name"] for k in before)


def test_something_not_on_the_menu_has_no_price():
    assert price("bistro", "burger kayu") is None


# ── what the customer sees on the phone ──

def reply(order, order_notes=(), order_note=None):
    import main
    r = {"order": order, "total": 0, "state": {"order_notes": list(order_notes)}}
    if order_note is not None:
        r["order_note"] = order_note
    return main._bungkus_prices(r, {"branch": "bistro"})


def line(name, qty=1, mods=(), p=None):
    return {"name": name.title(), "qty": qty, "price": branches.engine("bistro").MENU[name]["price"] if p is None else p,
            "modifiers": list(mods)}


def test_the_order_card_shows_the_takeaway_price_only_on_the_packed_drink():
    r = reply([line("teh tarik", 2, ["bungkus"]), line("teh tarik"), line("roti canai", 1, ["bungkus"])])
    assert [i["price"] for i in r["order"]] == [2.80, 2.00, 1.70]
    assert r["total"] == round(2 * 2.80 + 2.00 + 1.70, 2)


def test_semua_bungkus_prices_every_drink_as_takeaway():
    r = reply([line("teh tarik"), line("milo"), line("roti canai")], order_notes=["semua bungkus"])
    assert [i["price"] for i in r["order"]] == [2.80, 4.10, 1.70] and r["total"] == 8.60


def test_a_drink_no_longer_packed_goes_back_to_the_table_price():
    r = reply([line("teh tarik", 1, [], p=2.80)])
    assert r["order"][0]["price"] == 2.00 and r["total"] == 2.00


def test_a_reply_without_an_order_is_left_alone():
    import main
    assert main._bungkus_prices({"text": "hai"}, {}) == {"text": "hai"}
    assert main._bungkus_prices(None, None) is None


# ── what is saved, and what the cashier sees ──

def cashier_items(client, shop, order_id):
    orders = client.get(f"/api/kds/orders?limit=300&branch={shop}").json()["orders"]
    return next(o for o in orders if o["id"] == order_id)["items"]


@pytest.mark.parametrize("shop", SHOPS)
def test_the_saved_order_and_the_cashier_screen_use_the_takeaway_button(client, shop):
    sent = client.post("/api/voice/order", json={"table_number": "T20", "branch": shop, "items": [
        {"name": "Teh Tarik", "qty": 2, "price": 2.00, "modifiers": ["bungkus"]},        # the phone's price is not trusted
        {"name": "Teh Tarik", "qty": 1, "price": 2.00, "modifiers": []},
        {"name": "Roti Canai", "qty": 1, "price": 1.70, "modifiers": ["bungkus"]}]}).json()
    roti = branches.engine(shop).MENU["roti canai"]["price"]
    assert sent["status"] == "sent" and sent["total"] == pytest.approx(2 * 2.80 + 2.00 + roti)
    items = cashier_items(client, shop, sent["order_id"])
    assert [(i["price"], i["qty"]) for i in items] == [(2.80, 2), (2.00, 1), (roti, 1)]
    assert "( T )" in items[0]["pos_name"] and "( T )" not in items[1]["pos_name"] and "( T )" not in items[2]["pos_name"]
    assert items[0]["note"] == "bungkus"


def test_semua_bungkus_on_the_whole_order_is_charged_and_shown(client):
    sent = client.post("/api/voice/order", json={"table_number": "T21", "branch": "jakel", "order_note": "semua bungkus",
                                                 "items": [{"name": "Milo", "qty": 1, "price": 3.10, "modifiers": []},
                                                           {"name": "Teh O", "qty": 3, "price": 1.70, "modifiers": []}]}).json()
    assert sent["total"] == pytest.approx(4.10 + 3 * 2.50)
    items = cashier_items(client, "jakel", sent["order_id"])
    assert [i["pos_name"] for i in items] == ["Milo ( T )", "Teh O ( T )"]


def test_an_order_at_the_table_is_charged_as_before(client):
    sent = client.post("/api/voice/order", json={"table_number": "T22", "branch": "vista",
                                                 "items": [{"name": "Teh Tarik", "qty": 2, "price": 9.99, "modifiers": ["kurang manis"]}]}).json()
    assert sent["total"] == pytest.approx(4.00)
    assert cashier_items(client, "vista", sent["order_id"])[0]["pos_name"] == "Teh Tarik"
