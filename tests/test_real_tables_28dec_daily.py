"""Real tables on 28 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


def N(item, *notes):
    return {"op": "note", "item": item, "notes": list(notes)}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("teh o s", "teh o ais"), ("tehos oneh", "teh o ais"),
    ("nescafe o ais kurang manis tio ais 1", "nescafe o ais kurang manis teh o ais 1"), ("at o ais 1", "teh o ais 1"),
    ("noti pelanda", "roti planta"), ("bati canai satu", "roti canai satu"),
    ("lagi goreng bagi goreng satu", "maggi goreng satu"),
    ("teh o satu", "teh o satu"), ("bagi goreng pisang satu", "bagi goreng pisang satu"), ("teh o suam", "teh o suam"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", SHOPS)
def test_teh_o_s_is_teh_o_ais(shop):                                         # Signature T41: sent as hot Teh O
    r, _ = turn(shop, "teh o s", {"ops": [A("teh o")]})
    assert got(r) == [("teh o ais", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_less_ice_is_written_only_when_said(shop):                           # Signature T41: sent
    order = [line(shop, "nescafe o ais", 1, ["kurang manis"]), line(shop, "teh o ais")]
    ai = {"ops": [N("nescafe o ais", "tak nak ais banyak"), N("teh o ais", "ais sikit")]}
    r, _ = turn(shop, "batu jah tengok ais 2", ai, order)
    assert got(r) == [("nescafe o ais", 1, ["kurang manis"]), ("teh o ais", 1, [])]
    for said in ("teh o ais tu ais sikit", "teh o ais less ice", "teh o ais jangan banyak ais"):
        r, _ = turn(shop, said, {"ops": [N("teh o ais", "ais sikit")]}, order)
        assert "ais sikit" in got(r)[1][2], said


def test_kai_is_not_kailan():                                                # Signature T40
    r, _ = turn("signature", "kai satu", {"ops": [A("kailan goreng")]})
    assert got(r) == []
    for said in ("kailan satu", "kai lan goreng satu"):
        r, _ = turn("signature", said, {"ops": [A("kailan goreng")]})
        assert got(r) == [("kailan goreng", 1, [])], said


def test_music_is_no_note():                                                 # Bistro T88: sent
    r, _ = turn("bistro", "roti canai 1 tak payah lagu roti canai", {"ops": [A("roti canai", 1, "tak payah lagu")]})
    assert got(r) == [("roti canai", 1, [])]


def test_going_home_is_no_dish():                                            # Signature T54
    r, _ = turn("signature", "limau ais kosong tak mahu pergi", {"ops": [A("limau ais", 1, "kosong")], "unmatched": ["pergi"]})
    assert got(r) == [("limau ais", 1, ["kosong"])] and "pergi" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_menu_staff_and_air_tebu_are_answered(shop):                         # Bistro T84, Sek 6 T27
    brain = branches.engine(shop).brain
    r, _ = turn(shop, "bawa menu", {"intent": "other"})
    assert r["text"] == brain.MENU_ANSWER
    r, _ = turn(shop, "panggil staff", {"intent": "other"})
    assert r["text"] == brain.STAFF_ANSWER
    r, _ = turn(shop, "air tebu", {"noise": ["air tebu"], "intent": "unclear"})
    assert "air tebu tak ada dalam menu" in r["text"].lower()
