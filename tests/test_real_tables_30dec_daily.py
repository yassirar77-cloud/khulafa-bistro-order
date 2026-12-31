"""Real tables on 30 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


def menu(shop):
    return branches.engine(shop).order_engine.MENU


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("air suam terus kau masak satu set", "air suam telur separuh masak satu set"),
    ("tulus tengah masak satu set", "telur separuh masak satu set"), ("half boy and", "telur separuh masak"),
    ("nescafe up 0", "nescafe o"), ("moti bakarkah ya", "roti bakar ya"),
    ("po ais", "teh o ais"), ("p o s", "teh o ais"), ("kopi o ais", "kopi o ais"), ("nescafe satu", "nescafe satu"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", SHOPS)
def test_half_boiled_eggs(shop):                                             # Sek 6 T21: the eggs never came
    for ai in ({"intent": "unclear"}, {"ops": [{"op": "note", "item": "roti bakar", "notes": ["setengah masak"]}]}):
        r, _ = turn(shop, "setengah masak", ai, [line(shop, "roti bakar")])
        assert got(r) == [("roti bakar", 1, []), ("telur 1/2 masak", 1, [])]
    r, _ = turn(shop, "setengah masak", {"intent": "unclear"}, [line(shop, "telur mata")])
    assert got(r) == [("telur mata", 1, [])]                                 # how to cook the egg they have


@pytest.mark.parametrize("shop", SHOPS)
def test_named_with_the_yes_is_written_once(shop):                           # Signature T69: two telur mata
    ask = {"offer": {"offer": "telur mata", "mode": "add", "qty": 1, "guess": True}}
    r, _ = turn(shop, "okey telur mata satu teh tarik roti canai",
                {"answer_to_aisha": "yes", "ops": [A("telur mata"), A("teh tarik"), A("roti canai")]}, (), dict(ask))
    assert got(r) == [("telur mata", 1, []), ("teh tarik", 1, []), ("roti canai", 1, [])]
    r, _ = turn(shop, "ya telur mata dua", {"answer_to_aisha": "yes", "ops": [A("telur mata", 2)]}, (), dict(ask))
    assert got(r) == [("telur mata", 2, [])]
    r, _ = turn(shop, "ya", {"answer_to_aisha": "yes", "intent": "order"}, (), dict(ask))
    assert got(r) == [("telur mata", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_hot_plain_water(shop):                                              # Bistro T83
    for said, notes in (("Tambah tambah tambah air kosong panas satu", ["tambah tambah"]), ("nak air kosong panas satu", [])):
        r, _ = turn(shop, said, {"ops": [A("air kosong", 1, *notes)]})
        assert got(r) == [("air suam", 1, ["panas"])], said
    r, _ = turn(shop, "air kosong satu", {"ops": [A("air kosong")]})
    assert got(r) == [("air kosong", 1, [])]


def test_a_request_is_written_once():                                        # Signature T41
    r, _ = turn("signature", "Capati kari kambing", {"ops": [A("capati", 1, "kari", "kari kambing")]})
    assert got(r) == [("capati", 1, ["kari kambing"])]
    r, _ = turn("bistro", "maggi goreng pedas kurang manis", {"ops": [A("maggi goreng", 1, "pedas", "kurang manis")]})
    assert got(r) == [("maggi goreng", 1, ["pedas", "kurang manis"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_tied_at_the_side(shop):                                             # Signature T42
    r, _ = turn(shop, "teh ais bungkus ikat tepi mangkuk", {"ops": [A("teh ais", 1, "bungkus")]})
    assert got(r) == [("teh ais", 1, ["bungkus", "ikat tepi mangkuk"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_a_count_names_no_dish(shop):                                        # Bistro T61
    two = [line(shop, "roti canai", 1, ["potong-potong"]), line(shop, "roti telur")]
    for op in (A("roti canai", 3), {"op": "set_qty", "item": "roti canai", "qty": 3}):
        r, _ = turn(shop, "3 biji", {"ops": [op]}, two)
        assert got(r) == [("roti canai", 1, ["potong-potong"]), ("roti telur", 1, [])]
    r, _ = turn(shop, "roti canai 3 biji", {"ops": [A("roti canai", 3)]}, [])
    assert got(r) == [("roti canai", 3, [])]


@pytest.mark.parametrize("shop", [s for s in SHOPS if "sup ayam" in menu(s)])
def test_which_soup(shop):                                                   # Signature T50
    for ai in ({"intent": "order", "noise": ["sup"]}, {"ops": [A("sup ayam"), A("sup cendawan"), A("sup daging")]}):
        r, _ = turn(shop, "Eh saya nak order ni eh boleh tak saya nak order sup sup sup", ai)
        assert got(r) == [] and "Sup Ayam" in r["text"] and "Susu" not in r["text"]
    r, _ = turn(shop, "sup ayam satu", {"ops": [A("sup ayam")]})
    assert got(r) == [("sup ayam", 1, [])]


def test_talk_is_not_a_missing_dish():                                       # Signature T50
    r, _ = turn("signature", "saya nak order nasi goreng Pattaya ada empat tayar", {"ops": [A("nasi goreng pattaya")], "unmatched": ["empat tayar"]})
    assert got(r) == [("nasi goreng pattaya", 1, [])] and "tayar" not in r["text"]
