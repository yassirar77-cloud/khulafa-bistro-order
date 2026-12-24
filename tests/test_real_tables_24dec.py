"""Real tables of 24 Dec (Signature): eggs counted one by one, and an order said again with "double"."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


def one_egg(shop):
    return next(k for k in ("telur 1/2 masak 1biji", "telur1/2masak1biji") if k in branches.engine(shop).MENU)


def total(r):
    return round(sum(l["price"] * l["qty"] for l in r["order"]), 2)


@pytest.mark.parametrize("shop", SHOPS)
def test_two_eggs_are_one_plate(shop):                                      # T27: written as two plates, RM6.40
    for said, notes in (("Telur separuh masak dua biji", ["telur separuh"]), ("telur setengah masak 2 biji", [])):
        r, _ = turn(shop, said, {"ops": [A("telur 1/2 masak", 2, *notes)]})
        assert got(r) == [("telur 1/2 masak", 1, ["2 biji"])] and total(r) == 3.2


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("word,n,price", [("satu", 1, 1.6), ("tiga", 3, 4.8), ("empat", 4, 6.4)])
def test_every_count_of_eggs_costs_what_the_eggs_cost(shop, word, n, price):
    r, _ = turn(shop, f"telur separuh masak {word} biji", {"ops": [A("telur 1/2 masak", n)]})
    assert total(r) == price
    assert (one_egg(shop) in [x[0] for x in got(r)]) == bool(n % 2)


def test_plates_without_a_count_of_eggs_stay():
    r, _ = turn("signature", "telur separuh masak dua", {"ops": [A("telur 1/2 masak", 2)]})
    assert got(r) == [("telur 1/2 masak", 2, [])]
    r, _ = turn("signature", "telur mata dua biji", {"ops": [A("telur mata", 2)]})
    assert got(r) == [("telur mata", 2, [])]


def test_a_real_request_on_the_eggs_is_kept():
    r, _ = turn("signature", "telur separuh masak dua biji asing", {"ops": [A("telur 1/2 masak", 2, "asing")]})
    assert ("telur 1/2 masak", 1) == got(r)[0][:2] and "asing" in " ".join(got(r)[0][2])


def talk(seq):
    order, state = [], None
    for said, ai in seq:
        r, _ = turn("signature", said, ai, order=order, state=state)
        order, state = r["order"], r["state"]
    return r


FIRST = ("ais kosong roti kosong dua", {"ops": [A("ais kosong"), A("roti canai", 2)]})
AGAIN = ("kosong roti kosong double", {"ops": [A("roti canai", 1, "double")], "noise": ["kosong"]})


def test_the_order_said_again_with_double_is_not_a_third_roti():           # T38
    r = talk([FIRST, AGAIN])
    assert sorted(got(r)) == [("ais kosong", 1, []), ("roti canai", 2, [])] and "Dah ada" in r["text"]
    r = talk([FIRST, AGAIN, ("ais kosong", {"ops": [A("ais kosong")]})])
    assert sorted(got(r)) == [("ais kosong", 1, []), ("roti canai", 2, [])] and "Dah ada" in r["text"]


@pytest.mark.parametrize("op", [
    {"op": "note", "item": "roti canai", "notes": ["kosong"]},
    {"op": "set_qty", "item": "roti canai", "qty": 2, "notes": ["kosong"]},
    {"op": "note", "item": "roti canai", "notes": ["double"]},
    {"op": "set_qty", "item": "roti canai", "qty": 2},
])
def test_said_again_however_the_ai_writes_it(op):
    r = talk([FIRST, (AGAIN[0], {"ops": [op]}), ("ais kosong", {"ops": [A("ais kosong")]})])
    assert sorted(got(r)) == [("ais kosong", 1, []), ("roti canai", 2, [])]


def test_a_request_that_was_missed_and_is_said_again_is_written():
    r = talk([("teh ais kurang manis", {"ops": [A("teh ais", 1, "kurang manis")]})])
    r2, _ = turn("signature", "teh ais kurang manis", {"ops": [{"op": "note", "item": "teh ais", "notes": ["kurang manis"]}]},
                 order=[dict(r["order"][0], modifiers=[])], state=r["state"])
    assert got(r2) == [("teh ais", 1, ["kurang manis"])]


def test_one_more_is_still_one_more():
    r = talk([FIRST, AGAIN, ("ais kosong satu lagi", {"ops": [A("ais kosong")]})])
    assert ("ais kosong", 2, []) in got(r)


def test_double_of_one_roti_or_a_double_on_the_menu_is_not_a_repeat():
    r = talk([("roti canai satu", {"ops": [A("roti canai")]}), ("roti canai double", {"ops": [A("roti canai", 1, "double")]})])
    assert sum(q for n, q, _ in got(r) if n == "roti canai") == 2
    r = talk([("maggi goreng dua", {"ops": [A("maggi goreng", 2)]}), ("maggi goreng double", {"ops": [A("maggi goreng double")]})])
    assert any("double" in n for n, _, _ in got(r))
