"""The real tables of 20 Dec 2026, 17:00 to 21:00 (Malaysia), after the "Maksud awak ...?" change went live."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, line, turn


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tehy1", "teh ais 1"),                                    # Sek 6 T18: the number glued to the drink
    ("milo2", "milo 2"),
    ("bukan saya extra george ori kosong", "bukan saya extra joss ori kosong"),   # Bistro T46
    ("saiz kosong", "ais kosong"),                          # Bistro T85
])
def test_what_the_phone_wrote_tonight_is_put_right(shop, heard, really):
    assert fix(shop, heard) == really


def test_tehy1_keeps_the_teh_ais():
    """Sek 6 T18: the AI read "tehy1" as Teh Ais, but the check that the dish was said dropped it."""
    r, _ = turn("sek6", "tehy1", {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": []}]})
    assert got(r) == [("teh ais", 1, [])]


def test_a_dish_after_a_stray_word_is_written_with_its_request():
    """Bistro T85: "english maggi goreng ayam tak nak sayur satu" - the AI set the dish aside as unknown and put
    "tak nak sayur" on a Nasi Goreng Ayam nobody ordered."""
    r, _ = turn("bistro", "english maggi goreng ayam tak nak sayur satu",
                {"ops": [{"op": "note", "item": "nasi goreng ayam", "notes": ["tak nak sayur"]}],
                 "unmatched": ["english maggi goreng ayam"]})
    assert got(r) == [("maggi goreng ayam", 1, ["tak nak sayur"])]
    assert "tak ada" not in r["text"]


def test_a_dish_said_alone_is_not_a_no():
    """Bistro T85: "maggi goreng" alone was taken as a "no" to Aisha's offer, and nothing was written."""
    order = [line("bistro", "maggi goreng ayam")]
    r, _ = turn("bistro", "maggi goreng", {"ops": [], "answer_to_aisha": "no", "intent": "other"}, order=order)
    assert ("maggi goreng", 1, []) in got(r)


def test_ais_kosong_said_as_saiz_kosong_is_written():
    r, _ = turn("bistro", "saiz kosong", {"ops": [], "answer_to_aisha": "no", "intent": "other"})
    assert got(r) == [("ais kosong", 1, [])]


def test_a_no_is_still_a_no():
    r, _ = turn("bistro", "tak nak", {"ops": [], "answer_to_aisha": "no", "intent": "other"})
    assert got(r) == []


def test_curry_with_the_roti_is_its_gravy():
    """Bistro T15: "roti kosong tiga bungkus kari ikan" - the kari ikan is poured on the roti, never "not on the
    menu"."""
    r, _ = turn("bistro", "roti kosong tiga bungkus kari ikan",
                {"ops": [{"op": "add", "item": "roti canai", "qty": 3, "notes": ["bungkus"]}],
                 "unmatched": ["kari ikan"]})
    assert got(r) == [("roti canai", 3, ["bungkus", "kari ikan"])]
    assert "tak ada" not in r["text"]


def test_curry_with_a_drink_is_not_a_gravy():
    r, _ = turn("bistro", "teh ais kari kambing",
                {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": []}], "unmatched": ["kari kambing"]})
    assert got(r) == [("teh ais", 1, [])]


def test_a_refusal_is_never_guessed_as_a_dish():
    """Bistro T46: "tak nak pantang tak nak" was answered "Maksud awak Kopi Jantan?"."""
    r, _ = turn("bistro", "tak nak pantang tak nak", {"ops": [], "intent": "unclear"})
    assert "Kopi Jantan" not in r["text"] and not (r.get("state") or {}).get("offer")
    assert got(r) == []


def test_no_sorry_for_the_start_of_a_dish_that_was_written():
    """Bistro T85 tried again: Maggi Goreng Ayam was written, and Aisha also said "Maaf, english maggi tak ada
    dalam menu kami"."""
    r, _ = turn("bistro", "english maggi goreng ayam tak nak sayur satu",
                {"ops": [{"op": "add", "item": "maggi goreng ayam", "qty": 1, "notes": ["tak nak sayur"]}],
                 "unmatched": ["english maggi"]})
    assert got(r) == [("maggi goreng ayam", 1, ["tak nak sayur"])]
    assert "tak ada" not in r["text"]


def test_a_dish_we_do_not_have_is_still_told():
    r, _ = turn("bistro", "nasi ayam penyet satu", {"ops": [], "unmatched": ["nasi ayam penyet"]})
    assert "tak ada" in r["text"] and got(r) == []
