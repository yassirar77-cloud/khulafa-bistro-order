"""Real tables on 22 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, turn


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("extra jones mangga tak nak susu", "extra joss mangga tak nak susu"),         # Bistro T88
    ("estrajus mangga tak nak susu", "extra joss mangga tak nak susu"),
    ("roti bakar 1 samukah ya mahu plantas sejak", "roti bakar 1 samukah ya mahu planta sejak"),   # T01
    ("roti bakar satu tak nak gaya planta saja", "roti bakar satu tak nak kaya planta saja"),       # T16
    ("jus mangga satu", "jus mangga satu"),                                         # left alone
    ("gaya baru", "gaya baru"),
])
def test_mishearings_of_22_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("said,notes", [
    ("extra jones mangga tak nak susu", ["tak nak susu", "extra jones"]),
    ("extra jus mangga tak nak susu aku tak nak tak nak lah", ["extra jus", "tak nak susu"]),
])
def test_extra_joss_own_name_is_not_a_note(said, notes):
    # T88: the kitchen got "Extra Joss Mangga (tak nak susu, extra jones)"
    r, _ = turn("bistro", said, {"ops": [{"op": "add", "item": "extra joss mangga", "qty": 1, "notes": notes}]})
    assert got(r) == [("extra joss mangga", 1, ["tak nak susu"])]


@pytest.mark.parametrize("left", [{"unmatched": ["plantas"]}, {"noise": ["planta"]}, {"unmatched": ["sejak", "planta"]}])
def test_planta_on_roti_bakar_is_kept(left):
    # T01: "Maaf, plantas tak ada dalam menu kami" and the planta was lost
    r, _ = turn("bistro", "roti bakar 1 samukah ya mahu plantas sejak",
                dict({"ops": [{"op": "add", "item": "roti bakar", "qty": 1, "notes": []}]}, **left))
    assert got(r) == [("roti bakar", 1, ["planta"])]
    assert "tak ada dalam menu" not in r["text"]


def test_a_real_left_over_dish_is_not_made_a_note():
    r, _ = turn("bistro", "roti bakar satu burger kayu",
                {"ops": [{"op": "add", "item": "roti bakar", "qty": 1, "notes": []}], "unmatched": ["burger kayu"]})
    assert got(r) == [("roti bakar", 1, [])]


@pytest.mark.parametrize("shop,said,unmatched,note", [
    ("bistro", "roti bakar satu tanah gaya planta saja", "roti bakar planta", "tak nak kaya planta saja"),   # T16
    ("bistro", "roti bakar planta", "roti bakar planta", "planta"),
    ("signature", "roti bakar kaya satu", "roti bakar kaya", "kaya"),
])
def test_roti_bakar_with_a_spread_is_roti_bakar(shop, said, unmatched, note):
    # with the real AI "roti bakar kaya" / "roti bakar planta" came back "tak ada dalam menu"
    r, _ = turn(shop, said, {"unmatched": [unmatched]})
    assert got(r) == [("roti bakar", 1, [note])]
    assert "tak ada dalam menu" not in r["text"]


def test_a_note_said_twice_is_written_once():
    # T16 with the real AI: "Roti Bakar (tak nak kaya planta saja, tak kaya)"
    r, _ = turn("bistro", "roti bakar satu tak nak kaya planta saja",
                {"ops": [{"op": "add", "item": "roti bakar", "qty": 1, "notes": ["tak nak kaya planta saja", "tak kaya"]}]})
    assert got(r) == [("roti bakar", 1, ["tak nak kaya planta saja"])]
