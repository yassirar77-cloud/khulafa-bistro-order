"""Real tables on 27 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


NAAN = [s for s in SHOPS if "naan biasa" in branches.engine(s).order_engine.MENU]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("kopi o i satu", "kopi o ais satu"), ("tewashima", "teh o ais limau"),
    ("ayam goreng bahagian tight", "ayam goreng bahagian thigh"), ("telur kau orang masak dua biji", "telur separuh masak dua biji"),
    ("kopi o ikan", "kopi o ikan"), ("nasi kosong satu", "nasi putih satu"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", NAAN)
@pytest.mark.parametrize("said", ["roti nan kosong", "rutinan", "rotinan"])
def test_naan_kosong_is_naan_biasa(shop, said):                              # Bistro T83: asked three times
    r, _ = turn(shop, said, {"unmatched": ["naan kosong"], "intent": "order"})
    assert got(r) == [("naan biasa", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_a_request_of_another_line_is_not_copied(shop):                      # Bistro T39: sent kurang manis
    order = [line(shop, "teh tarik", 1, ["kurang manis"])]
    r, _ = turn(shop, "Teh ais", {"ops": [A("teh ais", 1, "kurang manis")]}, order)
    assert got(r)[1] == ("teh ais", 1, [])
    for said in ("teh ais kurang manis", "teh ais sama juga"):
        r, _ = turn(shop, said, {"ops": [A("teh ais", 1, "kurang manis")]}, order)
        assert got(r)[1] == ("teh ais", 1, ["kurang manis"])


def test_the_half_boiled_egg_is_its_own_plate():                             # Bistro T31, T42
    r, _ = turn("bistro", "roti bakar telur separuh masak", {"ops": [A("roti bakar telur", 1, "separuh masak", "telur separuh")]})
    assert got(r) == [("roti bakar", 1, []), ("telur 1/2 masak", 1, [])]
    r, _ = turn("bistro", "roti telur bawang satu tose satu dengan telur tiga suku masak satu set",
                {"ops": [A("roti telur bawang"), A("thosai telur"), A("telur 3/4 masak")]})
    assert got(r) == [("roti telur bawang", 1, []), ("thosai biasa", 1, []), ("telur 3/4 masak", 1, [])]
    r, _ = turn("bistro", "roti telur satu telur separuh masak satu", {"ops": [A("roti telur"), A("telur 1/2 masak")]})
    assert got(r) == [("roti telur", 1, []), ("telur 1/2 masak", 1, [])]
    r, _ = turn("bistro", "roti bakar telur satu", {"ops": [A("roti bakar telur")]})
    assert got(r) == [("roti bakar telur", 1, [])]


def test_planta_is_spread_on_the_roti_bakar():                               # Bistro T31
    r, _ = turn("bistro", "teh tarik roti bakar kaya planta", {"ops": [A("teh tarik"), A("roti bakar kaya"), A("roti planta")]})
    assert got(r) == [("teh tarik", 1, []), ("roti bakar kaya", 1, ["planta"])]
    r, _ = turn("bistro", "roti bakar kaya satu roti planta satu", {"ops": [A("roti bakar kaya"), A("roti planta")]})
    assert got(r) == [("roti bakar kaya", 1, []), ("roti planta", 1, [])]


def test_no_gravy_in_a_drink():                                              # Bistro T27
    note = lambda k: {"ops": [{"op": "note", "item": k, "notes": ["banjir"]}]}
    r, _ = turn("bistro", "Banjir", note("teh o limau ais"), [line("bistro", "teh o limau ais")])
    assert got(r) == [("teh o limau ais", 1, [])]
    r, _ = turn("bistro", "Banjir", note("roti canai"), [line("bistro", "roti canai")])
    assert got(r) == [("roti canai", 1, ["banjir"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_no_egg_keeps_the_roti(shop):                                        # Signature T41: both roti were taken off
    r, _ = turn(shop, "roti canai dua", {"ops": [A("roti canai", 2)]})
    gone = {"ops": [{"op": "remove", "item": "roti canai", "qty": 2}]}
    r2, _ = turn(shop, "roti canai biasa telur tak nak telur tak nak", gone, [line(shop, "roti canai", 2)], r["state"])
    if "telur" in r["text"].lower():
        assert got(r2) == [("roti canai", 2, [])]
    r3, _ = turn(shop, "tak nak roti canai", gone, [line(shop, "roti canai", 2)], r["state"])
    assert got(r3) == []


def test_talk_is_not_read_back_as_a_dish():                                  # Bistro T40
    r, _ = turn("bistro", "apa-apa sakit hati teh ais satu", {"ops": [A("teh ais")], "unmatched": ["apa-apa sakit hati"]})
    assert "sakit" not in r["text"] and got(r) == [("teh ais", 1, [])]
