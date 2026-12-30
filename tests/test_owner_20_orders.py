"""The owner's 20 spoken orders of 30 Dec: Chrome heard 7 of them nearly right and Aisha did not know the spelling."""
import pytest

import branches
from tests.test_real_tables_16dec import got, turn

SHOPS = ["bistro", "vista", "sek6", "jakel", "signature"]


def fix(shop, said):
    return branches.engine(shop).brain.hearing.fix(said)


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("beriyani kambing", "briyani kambing"), ("Briani ayam satu", "briyani ayam satu"), ("berani ayam telur", "briyani ayam telur"),
    ("mi goreng daging", "mee goreng daging"), ("mie goreng ayam dua", "mee goreng ayam dua"), ("mi sup", "mee sup"),
    ("telur supermasak", "telur separuh masak"), ("telur super masak dua", "telur separuh masak dua"),
    ("extra jus anggo", "extra joss angur"), ("extra jus anggur satu", "extra joss angur satu"),
    ("teh tartarin ipis kau", "teh tarik nipis kaw"), ("sirap nipis", "sirap ais nipis"),
])
def test_the_owners_orders_are_put_right(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("heard,really", [("mi lakna goreng", "mee goreng ladna"), ("Mie Latna goreng", "mee goreng ladna"),
                                          ("kuetiau lad na", "kuetiau ladna"), ("nasi goreng lakna", "nasi goreng ladna")])
def test_ladna(heard, really):
    assert fix("bistro", heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["sirap nipis panas", "sirap ais nipis", "sirap limau nipis", "extra jus orange", "mi hun goreng",
                                  "kau orang ada apa", "dia berani", "daging merah satu", "nasi goreng, daging merah",
                                  "nasi goreng satu daging merah satu", "nasi goreng dan daging merah", "telur masak", "teh nipis kau ada"])
def test_other_words_are_left_alone(shop, said):
    assert fix(shop, said) == said


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,item,notes", [
    ("beriyani kambing", "briyani kambing", []), ("mi goreng daging", "mee goreng daging", []),
    ("telur supermasak", "telur 1/2 masak", []), ("extra jus anggo", "extra joss angur", []),
    ("teh tartarin ipis kau", "teh tarik", ["nipis", "kaw"]), ("sirap nipis", "sirap ais", ["nipis"]),
])
def test_the_dish_reaches_the_order(shop, heard, item, notes):
    r = turn(shop, heard, {"ops": [{"op": "add", "item": item, "qty": 1, "notes": notes}]})
    assert [(n, q, sorted(m)) for n, q, m in got(r)] == [(item, 1, sorted(notes))]


def test_every_menu_name_is_left_as_it_is():
    """Some shops' menus write "biriyani kosong": that spelling is a name there, not a mistake."""
    for shop in SHOPS:
        assert [n for n in branches.engine(shop).MENU if fix(shop, n) != n] == []


@pytest.mark.parametrize("shop", SHOPS)
def test_nasi_goreng_daging_merah(shop):
    """The owner: write Nasi Goreng Daging. Vista, Sek 6 and Signature sell the daging merah one by name: there it is that."""
    dish = "nasi goreng daging" if shop in ("bistro", "jakel") else "nasi goreng daging merah"
    assert (dish == "nasi goreng daging merah") == ("nasi goreng daging merah" in branches.engine(shop).MENU)
    assert fix(shop, "nasi goreng daging merah satu") == dish + " satu"
    r = turn(shop, "nasi goreng daging merah satu", {"ops": [{"op": "add", "item": dish, "qty": 1, "notes": []}]})
    assert got(r) == [(dish, 1, [])]
