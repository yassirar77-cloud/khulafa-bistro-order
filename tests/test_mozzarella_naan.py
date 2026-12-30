"""The owner's own test, 30 Dec: "roti naan cheese mozzarella satu" was written "Rotinan cheese Mozirella" and
not understood. Looking into it: at Khulafa Bistro even "naan cheese mozzarella", heard perfectly, was written
down as the plain Naan Cheese, and "naan mozzarella" as the Double."""
import pytest

import branches
from tests.test_real_tables_16dec import got, turn

SHOPS = {"bistro": "naan mozzerella cheese", "vista": "naan mozzarella cheese", "sek6": "naan mozzarella cheese",
         "signature": "naan mozzarella cheese"}


def fix(shop, said):
    return branches.engine(shop).brain.hearing.fix(said)


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["Rotinan cheese Mozirella", "roti naan cheese mozzarella", "naan cheese mozzarella",
                                  "naan mozzarella cheese", "naan mozzerella cheese", "naan mozzarella", "naan mozarella cheese",
                                  "naan mozurela cheese", "roti nan mozzarella", "nancy's mozzarella"])
def test_every_way_to_say_it_is_the_mozzarella_naan(shop, said):
    assert fix(shop, f"nak {said} satu") == f"nak {SHOPS[shop]} satu"


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("ai_says", ["naan cheese", "naan mozzarella double", None])
def test_the_order_has_the_mozzarella_naan_even_when_the_ai_picks_another(shop, ai_says):
    name = ai_says or SHOPS[shop]
    if name not in branches.engine(shop).MENU:
        pytest.skip("not sold here")
    r = turn(shop, "naan cheese mozzarella satu", {"ops": [{"op": "add", "item": name, "qty": 1, "notes": []}]})
    assert got(r) == [(SHOPS[shop], 1, [])]


def test_the_other_mozzarella_naans_stay_themselves():
    assert fix("bistro", "naan cheese mozzarella garlic satu") == "naan cheese mozzarella garlic satu"
    assert fix("bistro", "naan garlic mozzarella cheese satu") == "naan cheese mozzarella garlic satu"
    assert fix("bistro", "naan cheese mozzarella double satu") == "naan mozzarella double satu"
    assert fix("sek6", "naan cheese mozzarella garlic satu") == "naan cheese mozzarella garlic satu"      # not sold: as it was said


@pytest.mark.parametrize("shop", [*SHOPS, "jakel"])
@pytest.mark.parametrize("said,really", [
    ("rotinan cheese dua", "naan cheese dua"), ("rutinan garlic satu", "naan garlic satu"), ("roti nan butter", "naan butter"),
    ("naan cheese satu", "naan cheese satu"), ("roti cheese satu", "roti cheese satu"), ("rutinan satu", "naan biasa satu"),
    ("naan cheese, mozzarella", "naan cheese, mozzarella"),
])
def test_other_naans(shop, said, really):
    assert fix(shop, said) == really
