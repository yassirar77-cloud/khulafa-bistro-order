"""What real tables said from the afternoon of 18 Dec to the morning of 19 Dec 2026 (the server's record, read
when the owner asked "all ok"). Replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, turn


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


# 17:02 - "nasi kandar ayam bawang": the AI wrote Nasi Ayam Bawang (RM12) and it was changed to Nasi Ayam (RM8)
@pytest.mark.parametrize("shop", SHOPS)
def test_nasi_kandar_ayam_bawang_is_the_menus_nasi_ayam_bawang(shop):
    said = "saya nak lima ais tak nak busy dengan nasi kandar ayam bawang"
    r, _ = turn(shop, said, {"ops": [{"op": "add", "item": "limau ais", "qty": 1, "notes": ["tak nak biji"]},
                                     {"op": "add", "item": "nasi ayam bawang", "qty": 1, "notes": []}]})
    assert sorted(got(r)) == [("limau ais", 1, ["tak nak biji"]), ("nasi ayam bawang", 1, [])]
    plate = next(l for l in r["order"] if l["name"] == "Nasi Ayam Bawang")
    assert plate["price"] == 12.0 and plate["said"] == "Nasi Kandar Ayam Bawang"


def test_nasi_kandar_ayam_is_still_nasi_ayam():
    r, _ = turn("bistro", "nasi kandar ayam", add("nasi goreng ayam"))
    assert got(r) == [("nasi ayam", 1, [])]


# 17:44 - "Teh ais ais kosong": written as one Teh Ais with the note "kosong"
@pytest.mark.parametrize("shop", SHOPS)
def test_teh_ais_ais_kosong_is_two_drinks(shop):
    r, _ = turn(shop, "Teh ais ais kosong", {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": ["kosong"]}]})
    assert sorted(got(r)) == [("ais kosong", 1, []), ("teh ais", 1, [])]


def test_teh_ais_kosong_is_one_drink_with_no_sugar():
    r, _ = turn("bistro", "teh ais kosong", {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": ["kosong"]}]})
    assert got(r) == [("teh ais", 1, ["kosong"])]


# words the phones wrote
@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("Bro teh O ais laici dua", "Bro teh O ais lychee dua"),                    # 22:04
    ("extra jersey anggur besar", "extra joss angur besar"),                   # 00:11
    ("struggles anggur besar", "extra joss angur besar"),
    ("air anggur besar", "air angur besar"),
    ("thomas sayur tamur pedas tamu ayam tamu telur", "thomas sayur tak mahu pedas tak mahu ayam tak mahu telur"),   # 02:56
    ("susu lumbo", "susu lembu"),                                              # 16:52
    ("nancy kosong satu", "nasi putih satu"),                                  # 01:05 - the owner: nasi kosong
    ("nasi kosong satu", "nasi putih satu"),                                  # 01:05
])
def test_mishearings_of_the_night_are_put_right(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", ["vista", "sek6", "jakel"])
def test_teh_o_ais_laici_is_teh_o_lychee_ais(shop):
    eng = branches.engine(shop)
    said = fix(shop, "teh O ais laici dua")
    assert ("teh o ais lychee", "teh o lychee ais") in eng.brain.hearing.hints(said)
    r, _ = turn(shop, "teh O ais laici dua", {"ops": [{"op": "add", "item": "teh o lychee ais", "qty": 2, "notes": []}]})
    assert got(r) == [("teh o lychee ais", 2, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_extra_joss_anggur_is_heard_and_not_met_with_silence(shop):
    eng = branches.engine(shop)
    assert eng.brain.hearing.for_aisha("air anggur besar")
    r, _ = turn(shop, "extra jersey anggur besar", add("extra joss angur"))
    assert [n for n, _, _ in got(r)] == ["extra joss angur"]


@pytest.mark.parametrize("shop", SHOPS)
def test_nasi_kosong_is_plain_rice_and_ais_kosong_is_still_ais_kosong(shop):
    r, _ = turn(shop, "nancy kosong satu", add("nasi putih"))
    assert got(r) == [("nasi putih", 1, [])]
    assert fix(shop, "ais kosong satu") == "ais kosong satu"


# 19 Dec 07:19 - "nescafe of kosong panas": the phone wrote "of" for "O", and the milk Nescafe was written
@pytest.mark.parametrize("shop", SHOPS)
def test_nescafe_of_is_nescafe_o(shop):
    assert fix(shop, "nescafe of kosong panas") == "nescafe o kosong panas"
    assert fix(shop, "teh of ais") == "teh o ais"
    r, _ = turn(shop, "nescafe of kosong panas", {"ops": [{"op": "add", "item": "nescafe o", "qty": 1, "notes": ["kosong", "panas"]}]})
    assert [n for n, _, _ in got(r)] == ["nescafe o"]
