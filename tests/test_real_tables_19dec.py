"""What real tables said on 19 Dec 2026 and the morning of 20 Dec (the server's record, read when the owner
asked "all ok"). Replayed with the AI's own answers."""
import pytest

import branches
import waiter
from tests.test_real_tables_16dec_evening import SHOPS, add, got, turn


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


# Bistro T29, 01:13: "ais kosong satu", "buat dua", then "tak maju" (tak mahu) to "Ada lagi tak?" - it was not
# understood, the order was never sent, and eight minutes later: "order tadi aku order air kosong dua mana"
@pytest.mark.parametrize("said", ["tak maju", "Tak maju", "x maju"])
def test_tak_maju_is_no_more(said):
    assert waiter.yes_no(said) == "no"


@pytest.mark.parametrize("shop", SHOPS)
def test_tak_maju_after_ada_lagi_tak_goes_on_to_the_read_back(shop):
    eng = branches.engine(shop)
    order = [{"name": "Ais Kosong", "qty": 2, "price": 0.3, "modifiers": []}]
    r = eng.waiter.before("tak maju", order, {})
    assert r is not None and r["order"] == order


# the phone writes "kosong" as 0: Sek 6 T47 "ais 01", Bistro T32 "Roti 01", 18 Dec "Air 02"
@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("Saya nak order ais 01", "Saya nak order ais kosong 1"),
    ("Air 02", "Air kosong 2"),
])
def test_zero_is_kosong(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", SHOPS)
def test_numbers_that_are_numbers_stay(shop):
    assert fix(shop, "meja 10 teh ais 2") == "meja 10 teh ais 2"


@pytest.mark.parametrize("shop", ["bistro", "sek6"])
def test_ais_01_is_one_ais_kosong(shop):
    r, _ = turn(shop, "Saya nak order ais 01", add("ais kosong"))
    assert got(r) == [("ais kosong", 1, [])]


# Bistro T78, 21:47-21:51: "Nak kentang", "Kentang goreng" - twice not understood, then "French fries"
def test_kentang_goreng_is_french_fries():
    assert fix("bistro", "Kentang goreng") == "french fries"
    r, _ = turn("bistro", "Kentang goreng", add("french fries"))
    assert got(r) == [("french fries", 1, [])]


# Bistro T82, 10:03: "Tok garing satu" written as Teh C Ais (garing); the customer: "Menyampah pula"
@pytest.mark.parametrize("shop", SHOPS)
def test_a_dish_with_not_one_word_said_is_not_written(shop):
    r, _ = turn(shop, "Tok garing satu", {"ops": [{"op": "add", "item": "teh c ais", "qty": 1, "notes": ["garing"]}]})
    assert got(r) == []


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,item", [
    ("tarik kurang manis", "teh tarik"),          # half the name is enough
    ("bagi tose rawa", "tosai rawa a"),           # sounds like it
    ("teh haria", "teh halia"),
])
def test_dishes_said_in_part_or_misheard_are_still_written(shop, said, item):
    if item not in branches.engine(shop).MENU:
        pytest.skip("not on this shop's menu")
    r, _ = turn(shop, said, add(item))
    assert [n for n, _, _ in got(r)] == [item]


# Sek 6 T47, 22:36: "tanduri ayam satu" written as Ayam Tandori Staff (the staff's own price)
@pytest.mark.parametrize("shop", ["vista", "sek6"])
def test_a_staff_item_is_never_written_for_a_table(shop):
    r, _ = turn(shop, "tanduri ayam satu", add("ayam tandori staff"))
    assert got(r) == []
    assert "staff" not in r["text"].lower()


# Bistro T88, 13:17: "Maggi goreng pedas tambah telur dadar satu" - the AI put "maggie goreng pedas" aside as
# unknown, twice, and wrote nothing
def test_maggi_goreng_said_word_for_word_is_written_when_the_ai_sets_it_aside():
    r, _ = turn("bistro", "Maggi goreng pedas tambah telur dadar satu",
                {"ops": [], "unmatched": ["maggie goreng pedas"]})
    assert got(r) == [("maggi goreng", 1, ["pedas"])]


def test_a_dish_we_do_not_have_is_still_not_on_the_menu():
    r, _ = turn("bistro", "nasi ayam penyet satu", {"ops": [], "unmatched": ["nasi ayam penyet"]})
    assert got(r) == []


# Bistro T15, 21:05: "maggi goreng double telur mata tak nak saya" - the note was "tak nak saya"
@pytest.mark.parametrize("shop", SHOPS)
def test_tak_nak_saya_at_the_end_is_tak_nak_sayur(shop):
    assert fix(shop, "maggi goreng double telur mata tak nak saya").endswith("tak nak sayur")
    assert fix(shop, "tak nak saya punya").endswith("tak nak saya punya")


# Bistro T79, 18:32: "ais kosong nan nasi bujang" - Ais Kosong got the note "naan"
@pytest.mark.parametrize("shop", SHOPS)
def test_nan_between_two_dishes_is_dan(shop):
    assert "dan nasi bujang" in fix(shop, "ais kosong nan nasi bujang")
    assert fix(shop, "naan cheese satu") == "naan cheese satu"
