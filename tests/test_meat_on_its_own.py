"""The owner, 25 Dec: "if customer order plate of kambing, ayam cincang plate or daging plate do Aisha know".
A dish asked for without rice is one of the shop's own lauk - never murtabak, never rice, never "tak ada dalam menu"."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, line, turn

EVERY = [(s, k) for s in SHOPS for m in ("kambing", "daging", "ayam", "ikan")
         for k in branches.engine(s).brain.alone_dishes(m)]
WRONG = {"ops": [{"op": "add", "item": "murtabak kambing", "qty": 1, "notes": []}]}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["plate of kambing", "kambing satu plate", "kambing ala carte", "kambing alakat satu",
                                  "saya nak kambing sepinggan", "kambing asing", "kambing", "lamb plate one", "one plate mutton"])
@pytest.mark.parametrize("answer", [WRONG, {"unmatched": ["kambing"]}, {"intent": "question", "answer": "Murtabak kambing RM12.00."}])
def test_kambing_alone_asks_which(shop, said, answer):
    r, _ = turn(shop, said, answer)
    assert got(r) == []
    assert "Kambing Mysur" in r["text"] and "yang mana" in r["text"]
    assert "Murtabak" not in r["text"] and "tak ada dalam menu" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["daging plate", "daging satu plate", "daging ala carte", "plate daging"])
def test_daging_alone(shop, said):
    r, _ = turn(shop, said, {"ops": [{"op": "add", "item": "nasi daging" if shop != "jakel" else "daging mysur", "qty": 1,
                                      "notes": ["plate"]}]})
    if shop == "jakel":                              # its only daging
        assert got(r) == [("daging mysur", 1, [])]
    else:
        assert got(r) == [] and "yang mana" in r["text"] and "Daging" in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_the_price_of_a_plate_of_kambing(shop):
    r, _ = turn(shop, "kambing satu plate berapa ringgit", {"intent": "question", "answer": "Murtabak kambing RM12.00."})
    assert "Kambing Mysur RM12.00" in r["text"] and "Murtabak" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_then_they_name_it(shop):
    state = {}
    turn(shop, "kambing dua plate", WRONG, state=state)
    r, _ = turn(shop, "mysur", {"unmatched": ["mysur"]}, state=state)
    assert got(r) == [("kambing mysur", 2, [])]
    state = {}
    turn(shop, "kambing satu plate", WRONG, state=state)
    r, _ = turn(shop, "yang mysore satu", {"ops": [], "intent": "other"}, state=state)
    assert got(r) == [("kambing mysur", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_something_else_after_the_question(shop):
    state = {}
    turn(shop, "kambing satu plate", WRONG, state=state)
    r, _ = turn(shop, "teh ais satu", add("teh ais"), state=state)
    assert got(r) == [("teh ais", 1, [])]
    assert state.get("awaiting") != "lauk"


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["ayam cincang plate", "ayam cincang satu", "cincang plate", "daging cincang satu plate"])
def test_cincang_has_no_price(shop, said):
    r, _ = turn(shop, said, {"ops": [{"op": "add", "item": "ayam goreng", "qty": 1, "notes": ["cincang"]}]})
    assert got(r) == [] and "cincang" in r["text"] and "staf" in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_the_rest_of_the_order_stays(shop):
    r, _ = turn(shop, "kambing satu plate dengan teh ais satu", {"ops": WRONG["ops"] + add("teh ais")["ops"]})
    assert got(r) == [("teh ais", 1, [])] and "Kambing Mysur" in r["text"]


@pytest.mark.parametrize("shop,dish", EVERY)
def test_every_dish_on_its_own(shop, dish):
    for said in (f"{dish} satu plate", f"{dish} ala carte"):
        r, _ = turn(shop, said, {"ops": [{"op": "add", "item": dish, "qty": 1, "notes": ["plate"]}]})
        assert got(r) == [(dish, 1, [])], said


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,dish", [("nasi goreng kambing satu", "nasi goreng kambing"), ("briyani kambing satu plate", "briyani kambing"),
                                       ("nasi putih satu plate", "nasi putih")])
def test_other_plates_stay(shop, said, dish):
    r, _ = turn(shop, said, add(dish))
    assert got(r) == [(dish, 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_not_an_order_for_meat(shop):
    order = [line(shop, "nasi goreng ayam") if "nasi goreng ayam" in branches.engine(shop).MENU else line(shop, "teh ais")]
    name = order[0]["name"].lower()
    r, _ = turn(shop, "tak nak kambing", {"ops": [{"op": "note", "item": name, "notes": ["tak nak kambing"]}]}, order=order)
    assert [g[0] for g in got(r)] == [name] and "yang mana" not in r["text"]
    r, _ = turn(shop, "kambing bakar satu", {"unmatched": ["kambing bakar"]})
    assert got(r) == [] and "Kambing Mysur dan" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_one_question_and_no_plate_note(shop):
    r, _ = turn(shop, "teh ais satu dengan kambing asing", dict(add("teh ais"), unmatched=["kambing asing"], order_note="sepinggan"))
    assert got(r) == [("teh ais", 1, [])] and "sekali lagi" not in r["text"] and "sepinggan" not in r["text"]


def test_lamb_chop_and_shank_stay():
    for dish in ("lamb chop", "lamb shank"):
        r, _ = turn("bistro", f"{dish} satu", add(dish))
        assert got(r) == [(dish, 1, [])]
