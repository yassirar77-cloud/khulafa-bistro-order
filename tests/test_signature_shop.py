"""Khulafa Signature (Plaza Azalea, Sek 14; myPos "SEK14"), added 22 Dec 2026.

The owner: it has its own food and drink prices - follow exactly its myPos reports - and its tables are
44-71, 36-43 and 25-32."""
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import branches
from tests.test_real_tables_16dec_evening import got, turn

MENU = json.loads(Path("menus/signature.json").read_text(encoding="utf-8"))


def test_it_is_a_shop_of_its_own():
    assert branches.pick("signature") == "signature"
    assert branches.name("signature") == "Khulafa Signature"
    assert "D-SEK14" in MENU["source"]


def test_its_tables():
    assert branches.table_runs("signature") == "25-32, 36-71"
    t = branches.table_list("signature")
    assert t == list(range(25, 33)) + list(range(36, 72)) and len(t) == 44
    assert 33 not in t and 34 not in t and 35 not in t and 24 not in t and 72 not in t
    assert branches.table_runs("vista") == "13-37"              # the other shops are as they were


@pytest.mark.parametrize("name,price,takeaway", [
    # straight from its myPos daily reports, 4-18 Dec (the price rung most often)
    ("roti canai", 1.8, None), ("roti telur", 3.2, None), ("maggi goreng", 6.3, None), ("nasi ayam", 8.0, None),
    ("teh tarik", 2.0, 3.0), ("teh o ais", 2.3, 2.5), ("teh ais", 2.8, 3.0), ("milo ais", 4.2, 4.4),
    ("nescafe ais", 4.2, 4.4), ("air suam", 0.3, 0.5),
])
def test_its_own_prices(name, price, takeaway):
    row = MENU["items"][name]
    assert row["price"] == price
    assert row.get("takeaway_price") == takeaway


def test_its_prices_are_not_bistros():
    bistro = branches.engine("bistro").MENU
    eng = branches.engine("signature")
    assert eng.MENU["teh o ais"]["price"] == 2.3 != bistro["teh o ais"]["price"]
    assert eng.order_engine.line_price("teh o ais", [], "")["price"] == 2.3
    assert eng.order_engine.line_price("teh o ais", ["bungkus"], "")["price"] == 2.5


def test_takeaway_is_always_dearer_and_only_for_drinks():
    for k, r in MENU["items"].items():
        if "takeaway_price" in r:
            assert r["category"] == "drink" and r["takeaway_price"] > r["price"], k


def test_aisha_takes_an_order_there_at_its_prices():
    r, _ = turn("signature", "roti canai dua teh o ais satu", {"ops": [
        {"op": "add", "item": "roti canai", "qty": 2, "notes": []}, {"op": "add", "item": "teh o ais", "qty": 1, "notes": []}]})
    assert got(r) == [("roti canai", 2, []), ("teh o ais", 1, [])]
    assert [i["price"] for i in r["order"]] == [1.8, 2.3]


@pytest.fixture
def client():
    import main
    return TestClient(main.app)


def test_its_pages_and_qr_codes(client):
    assert client.get("/b/signature/table/T44").status_code == 200
    cfg = client.get("/api/kds/config?branch=signature").json()
    assert cfg["branch_name"] == "Khulafa Signature" and cfg["table_runs"] == "25-32, 36-71"
    assert "signature" in [b["id"] for b in client.get("/api/branches").json()["branches"]]
    svg = client.get("/api/qr/T25.svg?branch=signature", headers={"host": "shop.example", "x-forwarded-proto": "https"})
    assert svg.status_code == 200 and b"<svg" in svg.content
    page = open("static/qr.html").read()
    assert "table_runs" in page and 'id="meja"' in page
