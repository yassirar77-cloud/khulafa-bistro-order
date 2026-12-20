"""Real tables on 20 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
import brain
from tests.test_real_tables_16dec_evening import SHOPS, add, got, line, turn


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tarik kurang mandi 1", "tarik kurang manis 1"),                  # Bistro T01: "kurang mandi" went to the kitchen
    ("miloi satu", "milo ais satu"),                                   # Sek 7 T16: became a hot Milo
    ("milo oi satu", "milo ais satu"),
    ("milo satu", "milo satu"),                                        # left alone
    ("nak pergi mandi dulu", "nak pergi mandi dulu"),                  # "mandi" alone is left alone
])
def test_mishearings_of_20_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("said,ai", [
    # T29 had sent the order; Aisha answered with the price of air kosong, twice
    ("order tadi aku order air kosong dua mana",
     {"intent": "question", "answer": "Air kosong ada. RM0.30 untuk bungkus, RM0.50 untuk dalam botol."}),
    ("bukan tadi aku order dua air kosong mana ais kosong aku",
     {"intent": "question", "answer": "Ais kosong ada, harga RM0.30 (bungkus RM0.50)."}),
    ("kesampai lagi lambatnya", {"intent": "other"}),
    ("air saya tak sampai lagi", {"intent": "unclear"}),
])
def test_where_is_my_order_after_it_was_sent(said, ai):
    r, _ = turn("bistro", said, ai)
    assert got(r) == []
    assert r["text"] == brain.WAITING_SENT
    assert "RM" not in r["text"]


def test_where_is_my_order_when_it_was_never_sent():
    order = [line("bistro", "air kosong", 2)]
    r, _ = turn("bistro", "order tadi aku order air kosong dua mana", {"intent": "question", "answer": "Air kosong ada."},
                order)
    assert got(r) == [("air kosong", 2, [])]
    assert "confirm" in r["text"]


@pytest.mark.parametrize("said", ["teh tarik satu", "teh tarik mana satu lagi sedap", "tadi saya order teh tarik, tambah milo ais satu"])
def test_an_ordinary_order_is_not_taken_as_a_complaint(said):
    r, _ = turn("bistro", said, dict(add("teh tarik"), intent="order"))
    assert ("teh tarik", 1, []) in got(r)
    assert r["text"] != brain.WAITING_SENT
