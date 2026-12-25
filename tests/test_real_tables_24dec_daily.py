"""Real tables on 24 Dec (daily check), replayed with the AI's own answers."""
import pytest

import brain
import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("blue coffee kurang manis", "bru coffee kurang manis"), ("saya nak ada kopi bruce", "saya nak ada bru coffee"),   # Bistro T26
    ("bro coffee kurang mana satu", "bru coffee kurang manis satu"),
    ("magistup tak mahu sayur 1", "maggi sup tak mahu sayur 1"),                                     # Bistro T02
    ("teh o i story bawang", "teh o ais tosai bawang"), ("ao ais tersebawang", "teh o ais tosai bawang"),              # Bistro T37
    ("nasi putih 20 ekor 2 asing mangkuk", "nasi putih 2 sup ekor 2 asing mangkuk"),                                  # Sek 6 T32
    ("teho limau panas", "teh o limau panas"), ("lambat belacan satu", "sambal belacan satu"),
    ("teh tarik kau kurang manis", "teh tarik kaw kurang manis"),                                                     # Signature T28
    ("roti canai banjir keluar kari ayam", "roti canai banjir kuah kari ayam"), ("roti tolong", "roti telur"),
    # left alone
    ("nasi putih 20", "nasi putih 20"), ("kopi o ais", "kopi o ais"), ("teh tarik kau nak", "teh tarik kau nak"),
    ("dia keluar sekejap", "dia keluar sekejap"),
])
def test_mishearings_of_24_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("said", ["menu menu", "menu-menu menu menu", "tunjuk manii"])
def test_menu_menu_is_asking_for_the_menu(said):                             # Signature T26, T28
    r, _ = turn("signature", said, {"intent": "other"})
    assert r["text"] == brain.MENU_ANSWER


def test_what_shall_we_drink_is_not_a_dish():                                # Bistro T83
    r, _ = turn("bistro", "Teh ais satu mummy nak air apa", {"ops": [A("teh ais")], "unmatched": ["air apa"]})
    assert got(r) == [("teh ais", 1, [])] and "tak ada dalam menu" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_teh_panas_is_never_not_on_the_menu(shop):                           # Sek 6 T32
    r, _ = turn(shop, "teh panas", {"unmatched": ["teh panas"]})
    assert "tak ada dalam menu" not in r["text"]
    if "teh" in branches.engine(shop).brain.MENU:
        assert got(r) == [("teh", 1, ["panas"])]
    else:
        assert "Teh Tarik dan Teh O" in r["text"] and got(r) == []


def test_nescafe_not_coffee_changes_the_wrong_line():                        # Signature T25
    order = [line("signature", "teh tarik"), line("signature", "kopi tarik")]
    r, _ = turn("signature", "nescafe bukan coffee", {"unmatched": ["nescafe bukan coffee"]}, order)
    assert [n for n, _, _ in got(r)] == ["teh tarik", "nescafe"]


def test_nothing_is_guessed_when_two_lines_could_be_wrong():
    order = [line("signature", "kopi o"), line("signature", "kopi tarik")]
    r, _ = turn("signature", "nescafe bukan coffee", {"unmatched": ["nescafe bukan coffee"]}, order)
    assert [n for n, _, _ in got(r)] == ["kopi o", "kopi tarik"]


def test_the_note_goes_on_the_drink_it_was_said_for():                       # Bistro T62
    ai = {"ops": [{"op": "note", "item": "teh o ais", "qty": None, "notes": ["kurang manis"]}, A("teh o limau ais", 1, "kurang manis")]}
    order = [line("bistro", "teh o ais", 1, ["kosong"])]
    r, _ = turn("bistro", "kurang-kurang manis teh o ais limau kurang-kurang manis satu lagi", ai, order)
    assert got(r) == [("teh o ais", 1, ["kosong"]), ("teh o limau ais", 1, ["kurang manis"])]


def test_a_note_for_both_drinks_stays_on_both():
    ai = {"ops": [{"op": "note", "item": "teh o ais", "qty": None, "notes": ["kurang manis"]}, A("teh o limau ais", 1, "kurang manis")]}
    r, _ = turn("bistro", "teh o ais limau satu semua kurang manis", ai, [line("bistro", "teh o ais")])
    assert got(r) == [("teh o ais", 1, ["kurang manis"]), ("teh o limau ais", 1, ["kurang manis"])]


def test_the_dish_name_is_not_its_note():                                    # Signature T41
    r, _ = turn("signature", "ayam ada ayam", {"ops": [A("nasi ayam", 1, "ada ayam")]})
    assert got(r) == [("nasi ayam", 1, [])]


def test_indomie_is_not_dropped_without_a_word():                            # Signature T62
    r, _ = turn("signature", "ais kosong dua dengan Indomie telur mata satu", {"ops": [A("ais kosong", 2), A("telur mata")]})
    assert "sekali lagi" in r["text"]


def test_teh_cutting_keeps_cutting():                                        # Bistro T26
    r, _ = turn("bistro", "saya nak order teh cutting", {"ops": [A("teh")]})
    assert got(r) == [("teh", 1, ["cutting"])]
