"""Bistro T01, 20 Dec 2026 16:45: "air suam", "roti canai", "tosai telur" and "tosai bawang" were not understood.
The owner asked that Aisha never stop at "I don't know": when nothing could be written and the words sound like
dishes on the menu, she asks "Maksud awak ...?"."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, turn


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("aisyaham 1", "air suam 1"),
    ("toshibaung satu saja", "tosai bawang satu saja"),
    ("positif telur 1", "tosai telur 1"),
    ("tarik kurang mandi 1", "tarik kurang manis 1"),
    ("indonesia brila roti 0121", "indonesia brila roti canai 1"),
])
def test_what_the_phone_wrote_at_t01_is_put_right(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", SHOPS)
def test_aisyaham_is_air_suam(shop):
    if "air suam" not in branches.engine(shop).MENU:
        pytest.skip("no air suam here")
    r, _ = turn(shop, "aisyaham 1", add("air suam"))
    assert got(r) == [("air suam", 1, [])]


def test_tosai_telur_and_tosai_bawang_are_written():
    r, _ = turn("bistro", "positif telur 1", add("thosai telur"))
    assert got(r) == [("thosai telur", 1, [])]
    r, _ = turn("bistro", "toshibaung satu saja", add("thosai bawang"))
    assert got(r) == [("thosai bawang", 1, [])]


def test_kurang_mandi_is_one_note_kurang_manis():
    r, _ = turn("bistro", "tarik kurang mandi 1", {"ops": [{"op": "add", "item": "teh tarik", "qty": 1,
                                                             "notes": ["kurang manis"]}]})
    assert got(r) == [("teh tarik", 1, ["kurang manis"])]


# never "tak faham" when the words sound like a dish
def test_when_the_ai_finds_nothing_she_asks_maksud_awak():
    r, _ = turn("bistro", "toshibaung satu saja", {"ops": [], "intent": "unclear", "noise": ["toshibaung"]})
    assert r["text"].startswith("Maksud awak Thosai Bawang") and "faham" not in r["text"]
    assert r["state"]["offer"]["offer"] == "thosai bawang"


def test_ya_to_maksud_awak_writes_the_dish_with_its_number():
    eng = branches.engine("bistro")
    r, _ = turn("bistro", "positif telur dua", {"ops": [], "intent": "unclear", "unmatched": ["positif telur"]})
    y = eng.waiter.before("ya", [], r["state"])
    assert [(i["name"], i["qty"]) for i in y["order"]] == [("Thosai Telur", 2)]


def test_bukan_to_maksud_awak_asks_for_the_name_and_adds_nothing():
    eng = branches.engine("bistro")
    r, _ = turn("bistro", "positif telur dua", {"ops": [], "intent": "unclear", "unmatched": ["positif telur"]})
    n = eng.waiter.before("bukan", [], r["state"])
    assert n["order"] == [] and "sebut" in n["text"] and "faham" not in n["text"]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,missing", [("saya nak burger satu", "burger"), ("saya nak maggi king crab", "maggi king crab")])
def test_a_food_we_do_not_sell_is_never_guessed_into_something_else(shop, said, missing):
    r, _ = turn(shop, said, {"ops": [], "unmatched": [missing]})
    assert f"{missing} tak ada dalam menu" in r["text"] and "Maksud" not in r["text"]


@pytest.mark.parametrize("said", ["roti", "ayam", "nasi apa tu", "tambah dua"])
def test_a_plain_menu_word_is_not_guessed(said):
    assert branches.engine("bistro").brain.hearing.closest(said) == []


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,ai", [
    ("sublu devil", {"ops": [], "intent": "unclear"}),
    ("Tok garing satu", {"ops": [], "intent": "unclear"}),
    ("person 1", {"ops": [], "intent": "unclear"}),
    ("roti", {"ops": [], "intent": "unclear"}),
    ("nasi goreng ayam the voi", {"ops": [{"op": "add", "item": "nasi goreng ayam", "qty": 1, "notes": []}],
                                  "noise": ["the voi"]}),
])
def test_aisha_never_says_she_does_not_understand(shop, said, ai):
    for _ in range(3):
        r, _ = turn(shop, said, ai)
        assert "faham" not in r["text"].lower() and "tak dengar" not in r["text"].lower()
