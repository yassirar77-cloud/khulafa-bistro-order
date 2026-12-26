"""Real tables on 26 Dec (daily check), replayed with the AI's own answers."""
import pytest

import brain
import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tattari kurma manis", "teh tarik kurang manis"), ("sub tagging satu", "sup daging satu"), ("t o i", "teh o ais"),
    ("perancis ayam tandori satu sama kereta goreng tai", "naan cheese ayam tandoori satu sama kuey teow goreng thai"),
    ("ayam kurma satu", "ayam kurma satu"), ("kereta saya kat luar", "kereta saya kat luar"),        # left alone
    ("orang perancis datang", "orang perancis datang"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


def test_a_big_glass_is_written():                                           # Sek 6 T47: said twice, sent without it
    order = [line("sek6", "teh o ais"), line("sek6", "ais kosong")]
    r, _ = turn("sek6", "Ais kosong besar", {"ops": [{"op": "set_qty", "item": "ais kosong", "qty": 1}]}, order)
    assert got(r) == [("teh o ais", 1, []), ("ais kosong", 1, ["besar"])]
    ai = {"ops": [{"op": "set_qty", "item": "ais kosong", "qty": 1}, {"op": "note", "item": "teh o ais", "notes": ["besar", "ais besar"]}]}
    r, _ = turn("sek6", "Ais kosong besar teh ais besar", ai, order)
    assert got(r) == [("teh o ais", 1, ["besar"]), ("ais kosong", 1, ["besar"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_cawan_besar_after_the_drink(shop):                                  # Signature T31: "okey, takpe"
    r, _ = turn(shop, "teo ais cawan besar", {"intent": "order"}, [line(shop, "teh o ais")])
    assert got(r) == [("teh o ais", 1, ["besar"])]
    r, _ = turn(shop, "teh o ais cawan besar", {"intent": "order"}, [line(shop, "teh o ais", 1, ["besar"])])
    assert got(r) == [("teh o ais", 1, ["besar"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_besar_belongs_only_to_its_own_drink(shop):
    r, _ = turn(shop, "teh tarik satu teh o ais besar satu", {"ops": [A("teh tarik"), A("teh o ais", 1, "besar")]})
    assert got(r) == [("teh tarik", 1, []), ("teh o ais", 1, ["besar"])]


@pytest.mark.parametrize("said", ["Provide me a menu", "can I see the menu", "give me menu"])
def test_the_menu_asked_for_in_english(said):                                # Bistro T26: "saya tak pasti"
    r, _ = turn("bistro", said, {"intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."})
    assert r["text"] == brain.MENU_ANSWER


def test_satu_set_is_not_a_note():                                           # Bistro T42
    r, _ = turn("bistro", "telur tiga suku masak satu set", {"ops": [A("telur 3/4 masak")], "order_note": "satu set"})
    assert not r.get("order_note") and got(r) == [("telur 3/4 masak", 1, [])]
