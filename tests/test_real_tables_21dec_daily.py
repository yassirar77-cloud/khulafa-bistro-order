"""Real tables on 21 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, turn


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tengok air teh oi1", "tengok air teh o ais 1"),        # Bistro T80: Aisha read out every teh o price
    ("tehoi2", "teh o ais 2"),
    ("teh oi 1", "teh o ais 1"),
    ("teh oil", "teh oil"),                                  # left alone
])
def test_mishearings_of_21_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", SHOPS)
def test_kurang_manis_is_one_note_not_two(shop):
    # Sek 6 T18: the kitchen got "Ais Kosong (kurang, manis)"
    r, _ = turn(shop, "kurang manis ais kosong",
                {"ops": [{"op": "add", "item": "ais kosong", "qty": 1, "notes": ["kurang", "manis"]}]})
    assert got(r) == [("ais kosong", 1, ["kurang manis"])]


def test_notes_said_apart_stay_apart():
    r, _ = turn("bistro", "teh tarik kurang manis, ais sikit",
                {"ops": [{"op": "add", "item": "teh tarik", "qty": 1, "notes": ["kurang manis", "ais sikit"]}]})
    assert got(r) == [("teh tarik", 1, ["kurang manis", "ais sikit"])]
    r, _ = turn("bistro", "maggi goreng pedas bungkus",
                {"ops": [{"op": "add", "item": "maggi goreng", "qty": 1, "notes": ["pedas", "bungkus"]}]})
    assert got(r)[0][2] != ["pedas bungkus"]
