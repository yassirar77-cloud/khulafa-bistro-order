"""The AI may write a dish that is not on the menu, an empty name or no name at all. No answer of it may break a check:
a broken check throws the whole answer away, and the customer waits for nothing."""
import random

import pytest

from tests.test_real_tables_16dec_evening import SHOPS, line, turn

SAID = ["kosong roti kosong double", "telur separuh masak dua biji", "hantarkan air suam", "tak nak yang popular",
        "teh o ais satu lagi", "nak bayar", "tak jadi teh ais", "roti bakar planta", "nasi kandar ayam",
        "maggi goreng tu saya pun tahu yang lain", "tukar satu jadi bungkus", "satu", "itu je", "minum sini"]
ITEMS = ["roti canai", "xyz tak ada", "double", "", "ais kosong", "telur 1/2 masak", "teh tarik", None, "nasi", "air suam"]
NOTES = ["kosong", "double", "hantarkan", "", "kurang manis", "xyz", "roti canai", "meja 62"]


def odd_op(rnd):
    op = {"op": rnd.choice(["add", "note", "set_qty", "remove", "replace", "clear"]), "item": rnd.choice(ITEMS)}
    if rnd.random() < .7:
        op["qty"] = rnd.choice([1, 2, 3, None])
    if rnd.random() < .7:
        op["notes"] = rnd.sample(NOTES, rnd.randint(0, 2))
    if op["op"] == "replace":
        op["with"] = rnd.choice(ITEMS)
    return op


@pytest.mark.parametrize("shop", SHOPS)
def test_no_answer_of_the_ai_breaks_a_check(shop, capsys):
    rnd = random.Random(24)
    for _ in range(150):
        ai = {"ops": [odd_op(rnd) for _ in range(rnd.randint(0, 3))], "order_note": rnd.choice([None] + NOTES),
              "intent": rnd.choice(["order", "unclear", "done", "question", "recommend", None]),
              "unmatched": rnd.choice([[], ["xyz"], ["nasi kandar"]]), "answer_to_aisha": rnd.choice([None, "yes", "no"])}
        order = rnd.choice([[], [line(shop, "roti canai", 2)], [line(shop, "teh tarik"), line(shop, "roti canai", 2, ["kosong"])]])
        said = rnd.choice(SAID)
        turn(shop, said, ai, order=order, state={"last_said": rnd.choice(SAID)})
        assert " failed: " not in capsys.readouterr().out, (said, ai)


@pytest.mark.parametrize("op", [
    {"op": "add", "item": "xyz tak ada", "qty": 1, "notes": []},
    {"op": "replace", "item": "teh tarik", "with": None},
])
def test_a_dish_not_on_the_menu_with_a_note_for_the_order(op, capsys):
    turn("signature", "hantarkan xyz", {"ops": [op], "order_note": "hantarkan xyz"}, order=[line("signature", "teh tarik")])
    assert " failed: " not in capsys.readouterr().out
