"""Found on 19 Dec while trying Aisha through MejaPOS: "roti canai dua, teh tarik satu bungkus" was written as
two teh tarik (one plain, one bungkus). The "dua" is the roti canai's count."""
import pytest

from tests.test_real_tables_17dec_owner import ai, lines, run


@pytest.mark.parametrize("shop", ["bistro", "vista", "sek6", "jakel", "signature"])
def test_roti_canai_dua_teh_tarik_satu_bungkus(shop):
    new, _, _ = run(shop, "roti canai dua, teh tarik satu bungkus",
                    ai({"op": "add", "item": "roti canai", "qty": 2, "notes": []},
                       {"op": "add", "item": "teh tarik", "qty": 1, "notes": ["bungkus"]}))
    assert [(n, q, m) for n, q, m, _ in lines(new)] == [("Roti Canai", 2, ()), ("Teh Tarik", 1, ("bungkus",))]


def test_a_count_after_each_item_never_splits_the_next_drink():
    new, _, _ = run("bistro", "nasi goreng ayam tiga milo ais satu kurang manis",
                    ai({"op": "add", "item": "nasi goreng ayam", "qty": 3, "notes": []},
                       {"op": "add", "item": "milo ais", "qty": 1, "notes": ["kurang manis"]}))
    assert [(n, q, m) for n, q, m, _ in lines(new)] == [("Milo Ais", 1, ("kurang manis",)), ("Nasi Goreng Ayam", 3, ())]


def test_two_of_the_second_drink_one_bungkus_still_makes_two_lines():
    # the count is in front of each item here, so "dua" is the teh tarik's own
    new, _, _ = run("bistro", "satu roti canai, dua teh tarik satu bungkus",
                    ai({"op": "add", "item": "roti canai", "qty": 1, "notes": []},
                       {"op": "add", "item": "teh tarik", "qty": 2, "notes": ["bungkus"]}))
    assert [(n, q, m) for n, q, m, _ in lines(new)] == [("Roti Canai", 1, ()), ("Teh Tarik", 1, ()), ("Teh Tarik", 1, ("bungkus",))]


def test_count_after_the_drink_then_one_of_them_bungkus_still_makes_two_lines():
    new, _, _ = run("bistro", "roti canai satu, teh tarik dua satu bungkus",
                    ai({"op": "add", "item": "roti canai", "qty": 1, "notes": []},
                       {"op": "add", "item": "teh tarik", "qty": 2, "notes": ["bungkus"]}))
    assert [(n, q, m) for n, q, m, _ in lines(new)] == [("Roti Canai", 1, ()), ("Teh Tarik", 1, ()), ("Teh Tarik", 1, ("bungkus",))]
