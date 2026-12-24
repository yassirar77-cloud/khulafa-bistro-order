"""Real tables of 22-23 Dec that the daily check left: a customer turning down the bestsellers, a note naming its own dish."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def add(item):
    return {"op": "add", "item": item, "qty": 1, "notes": []}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,ai", [                                        # Signature T41
    ("tak nak yang tak nak yang popular nak yang", {"intent": "unclear"}),
    ("tak nak menu yang mainstream nak yang menu lain yang tengoklah apa tu", {"intent": "recommend"}),
    ("tak nak yang best seller nak yang tak boleh seller", {"intent": "unclear"}),
    ("alah ayam bawang nanti cantik maggi goreng tu saya pun tahu tak yang lain",
     {"ops": [add("ayam bawang"), add("maggi goreng")], "intent": "order", "noise": ["yang lain"]}),
])
def test_turning_down_the_bestsellers_gets_other_dishes(shop, said, ai):
    r, _ = turn(shop, said, ai)
    assert got(r) == []
    assert "Kami ada juga" in r["text"] and "Bestseller" not in r["text"]
    menu = branches.engine(shop).MENU
    for n in r["text"].split("juga ")[1].split(". ")[0].replace(" dan ", ", ").split(", "):
        assert n.lower() in menu or n.lower() + " a" in menu


@pytest.mark.parametrize("said,ai,want", [
    ("nak roti canai dengan yang lain teh tarik", {"ops": [add("roti canai"), add("teh tarik")]},
     [("roti canai", 1, []), ("teh tarik", 1, [])]),
    ("maggi goreng satu tak nak sayur", {"ops": [dict(add("maggi goreng"), notes=["tak nak sayur"])]},
     [("maggi goreng", 1, ["tak nak sayur"])]),
])
def test_an_order_is_still_an_order(said, ai, want):
    r, _ = turn("signature", said, ai)
    assert got(r) == want


def test_nothing_else_is_still_done():
    r, _ = turn("bistro", "tak ada yang lain itu je", {"intent": "done"}, order=[line("bistro", "teh tarik")])
    assert "Kami ada juga" not in r["text"]


def test_asking_what_is_good_still_gets_the_bestsellers():
    r, _ = turn("signature", "apa yang best", {"intent": "recommend"})
    assert "Bestseller" in r["text"]


def test_a_note_that_only_names_the_dish_is_dropped():
    # Bistro T81: Air Suam with the note "hantarkan air suam" for the whole order
    r, _ = turn("bistro", "hantarkan hantarkan air suam", {"ops": [add("air suam")], "order_note": "hantarkan air suam"})
    assert got(r) == [("air suam", 1, [])] and not r.get("order_note")


def test_a_real_note_for_the_order_is_kept():
    r, _ = turn("bistro", "air suam satu meja 62", {"ops": [add("air suam")], "order_note": "meja 62"})
    assert r["order_note"] == "meja 62"
