"""Real tables on 19 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("telur dada satu", "telur dadar satu"),                                             # Bistro T88
    ("maggi goreng double telur mata tak nak saya", "maggi goreng double telur mata tak nak sayur"),   # T15
    ("teh oi 1", "teh o ais 1"),                                                          # Bistro T83
    ("tehoi 1", "teh o ais 1"),                                                           # Vista T31, 18 Dec
    ("saya tak nak saya punya", "saya tak nak saya punya"),                               # left alone
    ("tak nak saya, teh tarik satu", "tak nak saya, teh tarik satu"),                     # nothing before it
])
def test_mishearings_of_19_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


def test_maggi_goreng_pedas_is_maggi_goreng_not_off_the_menu():
    # T88: "Maggi goreng pedas tambah telur dadar satu" -> "maggie goreng pedas tak ada dalam menu"
    r, _ = turn("bistro", "Maggi goreng pedas tambah telur dadar satu",
                {"ops": [], "unmatched": ["maggie goreng pedas"]})
    assert ("maggi goreng", 1, ["pedas"]) in got(r)
    assert "tak ada dalam menu" not in r["text"]


def test_nasi_goreng_kampung_telur_mata_is_the_dish_and_the_egg():
    # T88: "Nasi goreng kampung telur mata nak tahu banyak" -> "tak ada dalam menu"
    r, _ = turn("bistro", "Nasi goreng kampung telur mata nak tahu banyak",
                {"ops": [], "unmatched": ["nasi goreng kampung telur mata"]})
    assert got(r) == [("nasi goreng kampung", 1, []), ("telur mata", 1, [])]


def test_a_dish_the_customer_never_said_is_not_made_up_from_an_unmatched_phrase():
    r, _ = turn("bistro", "nasi goreng tomato pedas", {"ops": [], "unmatched": ["nasi goreng tomato pedas"]})
    assert got(r) == [] and "tak ada dalam menu" in r["text"]


def test_roti_sardin_bawang_cili_telur_keeps_the_requests():
    # T78: the AI wrote Roti Sardin and dropped "bawang cili telur"
    r, _ = turn("bistro", "Roti sardin bawang cili telur boleh",
                {"ops": [{"op": "add", "item": "roti sardin", "qty": 1, "notes": []}]})
    assert got(r) == [("roti sardin", 1, ["bawang cili telur"])]


def test_a_plain_order_gets_no_note():
    r, _ = turn("bistro", "roti sardin satu boleh", {"ops": [{"op": "add", "item": "roti sardin", "qty": 1, "notes": []}]})
    assert got(r) == [("roti sardin", 1, [])]


def _order():
    return [line("bistro", "nescafe", 1, ["kosong", "panas"]), line("bistro", "roti canai")]


def test_tak_jadi_order_bye_clears_the_order_and_never_asks_for_a_yes():
    # T35: Aisha read the order back and asked "betul ke pesanan ni?"
    state = {}
    r, _ = turn("bistro", "tak apalah terima kasih tak jadi order lah bye", {"ops": [], "intent": "done"},
                _order(), state)
    assert got(r) == [] and state.get("awaiting") != "confirm"


def test_tak_jadi_order_with_a_dish_named_takes_off_only_that_dish():
    r, _ = turn("bistro", "tak jadi order roti canai", {"ops": [{"op": "remove", "item": "roti canai"}]}, _order())
    assert got(r) == [("nescafe", 1, ["kosong", "panas"])]


def test_terima_kasih_alone_still_reads_the_order_back():
    state = {}
    r, _ = turn("bistro", "okey terima kasih", {"ops": [], "intent": "done"}, _order(), state)
    assert len(got(r)) == 2 and state.get("awaiting") == "confirm"


def test_tambah_telur_dadar_is_an_egg_on_the_bill():
    # T88, real AI on the replay: "tambah telur dadar satu" written as a note on the Maggi
    r, _ = turn("bistro", "Maggi goreng pedas tambah telur dadar satu",
                {"ops": [{"op": "add", "item": "maggi goreng", "qty": 1, "notes": ["pedas", "tambah telur dadar satu"]}]})
    assert got(r) == [("maggi goreng", 1, ["pedas"]), ("telur dadar", 1, [])]


def test_tambah_nasi_stays_a_request():
    r, _ = turn("bistro", "nasi goreng kampung tambah nasi",
                {"ops": [{"op": "add", "item": "nasi goreng kampung", "qty": 1, "notes": ["tambah nasi"]}]})
    assert got(r) == [("nasi goreng kampung", 1, ["tambah nasi"])]


def test_tak_nak_sayur_goes_on_the_maggi_not_the_egg():
    # T15: "maggi goreng double telur mata tak nak saya"
    r, _ = turn("bistro", "maggi goreng double telur mata tak nak saya",
                {"ops": [{"op": "add", "item": "maggi goreng double", "qty": 1, "notes": []},
                         {"op": "add", "item": "telur mata", "qty": 1, "notes": ["tak nak sayur"]}]})
    assert got(r) == [("maggi goreng double", 1, ["tak nak sayur"]), ("telur mata", 1, [])]
