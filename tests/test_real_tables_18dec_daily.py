"""Replays of real tables on 18 Dec (daily check): what the AI wrote, and what the order must say after the checks."""
import json
import pathlib

import pytest

import branches
import brain


def _ops(*items):
    return [{"op": "add", "item": i, "qty": q, "notes": list(n)} for i, q, n in items]


def test_ayam_tak_nak_isi_takes_the_place_of_ayam_nak_isi():
    # Bistro T82: "Ayam nak isi", then "Ayam tak nak isi" - the line had both
    order = [{"name": "Maggi Goreng Ayam", "qty": 1, "price": 8.0,
              "modifiers": ["tak nak sayur", "ayam nak isi", "pedas"]}]
    new, _, _ = brain.apply([{"op": "note", "item": "maggi goreng ayam",
                              "notes": ["tak nak sayur", "ayam tak nak isi", "pedas"]}], order)
    assert new[0]["modifiers"] == ["tak nak sayur", "pedas", "ayam tak nak isi"]


@pytest.mark.parametrize("old,new,kept", [
    (["pedas"], ["tak pedas"], ["tak pedas"]),
    (["tak nak sayur"], ["kurang manis"], ["tak nak sayur", "kurang manis"]),
    (["kurang manis"], ["ais sikit"], ["kurang manis", "ais sikit"]),
])
def test_only_the_opposite_note_is_replaced(old, new, kept):
    assert brain._with_new_notes(old, new) == kept


def test_telur_separuh_is_not_written_on_the_roti_pisang():
    # Bistro T82: "telur separuh masak satu roti pisang satu ..." - Roti Pisang got the note "telur separuh"
    data = {"ops": _ops(("telur 1/2 masak", 1, []), ("roti pisang", 1, ["telur separuh"]), ("milo ais", 1, []),
                        ("air kosong", 1, []))}
    out = brain.no_note_from_another_dish(
        data, "Nak order telur separuh masak satu roti pisang satu Milo ais satu air kosong panas satu")
    assert out["ops"][1]["notes"] == []
    assert [o["item"] for o in out["ops"]] == ["telur 1/2 masak", "roti pisang", "milo ais", "air kosong"]


def test_a_note_said_after_the_dish_is_kept():
    data = {"ops": _ops(("roti canai", 1, ["telur separuh"]), ("telur 1/2 masak", 1, []))}
    out = brain.no_note_from_another_dish(data, "roti canai telur separuh dengan telur separuh masak")
    assert out["ops"][0]["notes"] == ["telur separuh"]


@pytest.mark.parametrize("shop", ["sek6", "bistro", "vista", "jakel"])
def test_teh_o_ais_laici_is_the_lychee_drink_not_plain_teh_o_ais(shop):
    # Sek 6 T19: "Bro teh O ais laici dua" - the AI dropped "laici" and wrote 2 plain Teh O Ais
    b = branches.engine(shop).brain
    out = b.flavour_not_dropped({"ops": _ops(("teh o ais", 2, [])), "unmatched": []}, "Bro teh O ais laici dua")
    assert out["ops"] == _ops(("teh o lychee ais", 2, []))


def test_a_flavour_the_shop_does_not_have_is_said_to_be_off_the_menu():
    b = branches.engine("bistro").brain
    out = b.flavour_not_dropped({"ops": _ops(("limau ais", 1, [])), "unmatched": []}, "limau ais mangga satu")
    assert out["ops"] == [] and out["unmatched"] == ["limau ais mangga"]


@pytest.mark.parametrize("ops,said", [
    ((("teh ais", 1, []),), "teh ais orange juice"),
    ((("teh ais", 1, []), ("orange juice", 1, [])), "teh ais orange juice"),
    ((("teh o ais", 1, []),), "teh o ais satu"),
    ((("extra joss anggur", 1, []),), "Ais kosong extra joss anggur"),
])
def test_a_drink_with_no_flavour_after_it_is_left_alone(ops, said):
    b = branches.engine("bistro").brain
    out = b.flavour_not_dropped({"ops": _ops(*ops), "unmatched": []}, said)
    assert out["ops"] == _ops(*ops) and out["unmatched"] == []


def test_vista_has_no_glued_drink_name_for_aisha_to_say():
    # Vista T31: "tehoi 1" was rung and read back as "Teholimauais"
    menu = json.loads(pathlib.Path(__file__).resolve().parent.parent.joinpath("menus/vista.json").read_text())
    menu = menu["items"]
    assert "teholimauais" not in menu
    assert menu["teh o limau ais"]["pos_name"] == "Teh O Limau Ais"


@pytest.mark.parametrize("shop", ["bistro", "sek6", "vista", "jakel"])
@pytest.mark.parametrize("said,heard", [
    ("roti canai telur satu", "roti telur satu"),                 # Aisha's own offer said back
    ("nak roti canai telur bawang dua", "nak roti telur bawang dua"),
    ("roti canai telur mata satu", "roti canai dengan telur mata satu"),   # a roti canai and a fried egg
    ("roti canai telur separuh", "roti canai dengan telur separuh"),
])
def test_roti_canai_telur_is_roti_telur(shop, said, heard):
    assert branches.engine(shop).brain.hearing.fix(said) == heard


def test_an_egg_ordered_is_not_also_written_on_the_roti():
    data = {"ops": _ops(("roti canai", 1, ["telur separuh"]), ("telur 1/2 masak", 2, []))}
    out = brain.no_note_from_another_dish(data, "roti canai dengan telur separuh dua")
    assert out["ops"][0]["notes"] == []


def test_a_note_with_no_other_dish_like_it_is_kept():
    data = {"ops": _ops(("roti canai", 1, ["telur separuh"]), ("teh tarik", 1, []))}
    out = brain.no_note_from_another_dish(data, "roti canai telur separuh dengan teh tarik")
    assert out["ops"][0]["notes"] == ["telur separuh"]
