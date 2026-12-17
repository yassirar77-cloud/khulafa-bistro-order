"""The owner's own test at Bistro table 1 on 17 Dec, and the slang trial run against the real AI that day.
Each case is the AI's real answer, put through Aisha's own checks."""
import json

import pytest

import branches


def run(shop, said, ai, order=(), note=""):
    eng = branches.engine(shop)
    speech = eng.brain.hearing.fix(said)
    data = eng.brain.check(json.loads(json.dumps(ai)), speech, [], list(order))
    new, _, _ = eng.brain.apply(data["ops"], list(order))
    total = eng.order_engine.reprice(new, "; ".join(x for x in [note, data.get("order_note") or ""] if x))
    return new, total, data


def lines(order):
    return sorted((l["name"], l["qty"], tuple(l["modifiers"]), l["price"]) for l in order)


def ai(*ops, unmatched=(), order_note=None, intent="order"):
    return {"ops": list(ops), "intent": intent, "unmatched": list(unmatched), "order_note": order_note, "noise": []}


TT_AWAY = [{"name": "Teh Tarik", "qty": 1, "price": 2.8, "modifiers": ["bungkus"]}]
TT_HERE = [{"name": "Teh Tarik", "qty": 1, "price": 2.0, "modifiers": []}]


# ── bungkus on the order, then the same drink to have here ──

def test_satu_teh_tarik_nak_minum_after_a_bungkus_one_is_a_second_teh_tarik():
    new, total, _ = run("bistro", "satu teh tarik nak minum", ai(), TT_AWAY)
    assert lines(new) == [("Teh Tarik", 1, ("bungkus",), 2.8), ("Teh Tarik", 1, ("minum sini",), 2.0)] and total == 4.8


def test_minum_di_kedai_is_written_minum_sini_and_charged_the_table_price():
    said = "tak yang satu lagi saya nak teh tarik nak minum di kedai"
    new, total, _ = run("bistro", said, ai({"op": "add", "item": "teh tarik", "qty": 1, "notes": ["untuk makan di kedai"]}), TT_AWAY)
    assert lines(new) == [("Teh Tarik", 1, ("bungkus",), 2.8), ("Teh Tarik", 1, ("minum sini",), 2.0)] and total == 4.8


def test_teh_tarik_bungkus_satu_after_one_to_drink_here_is_a_second_teh_tarik():
    new, total, _ = run("bistro", "teh tarik bungkus satu", ai({"op": "note", "item": "teh tarik", "notes": ["bungkus"]}), TT_HERE)
    assert lines(new) == [("Teh Tarik", 1, (), 2.0), ("Teh Tarik", 1, ("bungkus",), 2.8)] and total == 4.8


def test_teh_tarik_tu_bungkus_changes_the_one_ordered():
    new, total, _ = run("bistro", "teh tarik tu bungkus", ai({"op": "note", "item": "teh tarik", "notes": ["bungkus"]}), TT_HERE)
    assert lines(new) == [("Teh Tarik", 1, ("bungkus",), 2.8)]


def test_lagi_alone_does_not_order_everything_again():
    order = TT_AWAY + [{"name": "Teh Tarik", "qty": 1, "price": 2.0, "modifiers": ["minum sini"]}]
    copy = ai({"op": "add", "item": "teh tarik", "qty": 1, "notes": ["bungkus"]},
              {"op": "add", "item": "teh tarik", "qty": 1, "notes": ["untuk makan di kedai"]})
    new, total, data = run("bistro", "lagi", copy, order)
    assert data["ops"] == [] and total == 4.8


def test_the_owners_whole_sentence():
    said = "bagi saya teh tarik minum di kedai satu teh tarik bungkus 1 nasi kandar ayam goreng ku asing satu"
    answer = ai({"op": "add", "item": "teh tarik", "qty": 1, "notes": []},
                {"op": "add", "item": "teh tarik", "qty": 1, "notes": ["bungkus"]}, unmatched=["nasi kandar ayam goreng"])
    new, total, data = run("bistro", said, answer)
    assert lines(new) == [("Nasi Ayam", 1, ("ayam goreng", "kuah asing"), 8.0),
                          ("Teh Tarik", 1, (), 2.0), ("Teh Tarik", 1, ("bungkus",), 2.8)]
    assert total == 12.8 and data["unmatched"] == []


# ── nasi kandar and kuah ──

def test_ku_asing_is_kuah_asing():
    assert branches.engine("bistro").brain.hearing.fix("nasi ayam ku asing") == "nasi ayam kuah asing"


def test_ayam_goreng_on_a_nasi_ayam_is_never_a_second_dish():
    new, total, _ = run("bistro", "nasi kandar ayam goreng kuah asing satu",
                        ai({"op": "add", "item": "nasi ayam", "qty": 1, "notes": ["ayam goreng", "kuah asing"]}))
    assert lines(new) == [("Nasi Ayam", 1, ("ayam goreng", "kuah asing"), 8.0)]


@pytest.mark.parametrize("shop,said,dish,qty", [
    ("bistro", "nasi kandar ayam satu", "Nasi Ayam", 1),
    ("sek6", "nasi kandar ikan dua kuah banjir", "Nasi Putih Ikan", 2),
    ("jakel", "nasi kandar daging satu", "Nasi Daging", 1),
    ("vista", "nasi kandar biasa kuah campur", "Nasi Putih", 1),
    ("vista", "nasi kandar kambing satu", "Nasi Kambing", 1),
])
def test_a_nasi_kandar_the_ai_could_not_place_is_rung_by_its_dish(shop, said, dish, qty):
    new, _, data = run(shop, said, ai(unmatched=[" ".join(said.split()[:3])]))
    assert [(l["name"], l["qty"]) for l in new] == [(dish, qty)] and data["unmatched"] == []


# ── two of a drink, each its own way ──

def test_dua_teh_tarik_satu_bungkus_satu_minum_sini():
    new, total, data = run("sek6", "dua teh tarik satu bungkus satu minum sini",
                           ai({"op": "add", "item": "teh tarik", "qty": 2, "notes": []}, order_note="satu bungkus satu minum sini"))
    assert lines(new) == [("Teh Tarik", 1, ("bungkus",), 2.8), ("Teh Tarik", 1, ("minum sini",), 2.0)] and total == 4.8
    assert not data.get("order_note")


def test_satu_kurang_gula_satu_kaw_is_two_teh_tarik():
    new, _, _ = run("vista", "teh tarik satu kurang gula satu kaw",
                    ai({"op": "add", "item": "teh tarik", "qty": 1, "notes": ["kurang gula", "kaw"]}))
    assert lines(new) == [("Teh Tarik", 1, ("kaw",), 2.0), ("Teh Tarik", 1, ("kurang gula",), 2.0)]


def test_teh_tarik_dua_satu_kurang_manis():
    new, _, _ = run("bistro", "teh tarik dua satu kurang manis",
                    ai({"op": "add", "item": "teh tarik", "qty": 2, "notes": ["kurang manis"]}))
    assert lines(new) == [("Teh Tarik", 1, (), 2.0), ("Teh Tarik", 1, ("kurang manis",), 2.0)]


def test_tukar_satu_jadi_bungkus_changes_one_of_two():
    new, total, _ = run("bistro", "tukar satu jadi bungkus",
                        ai({"op": "replace", "item": "teh tarik", "with": "teh tarik", "notes": ["bungkus"]}, intent="change"),
                        [{"name": "Teh Tarik", "qty": 2, "price": 2.0, "modifiers": []}])
    assert lines(new) == [("Teh Tarik", 1, (), 2.0), ("Teh Tarik", 1, ("bungkus",), 2.8)] and total == 4.8


# ── an order note is for every drink only when meant so ──

def test_tapau_said_for_a_second_milo_does_not_make_the_first_one_bungkus():
    new, total, data = run("sek6", "milo ais satu lagi tapau",
                           ai({"op": "add", "item": "milo ais", "qty": 1, "notes": ["bungkus"]}, order_note="tapau"),
                           [{"name": "Milo Ais", "qty": 1, "price": 3.6, "modifiers": []}])
    assert lines(new) == [("Milo Ais", 1, (), 3.6), ("Milo Ais", 1, ("bungkus",), 4.1)] and total == 7.7
    assert not data.get("order_note")


@pytest.mark.parametrize("note,away", [("semua bungkus", True), ("bungkus", True), ("tapau semua", True),
                                       ("satu bungkus satu minum sini", False), ("kurang pedas", False)])
def test_order_note_for_every_line(note, away):
    eng = branches.engine("jakel").order_engine
    order = [{"name": "Teh O Ais", "qty": 2, "price": 2.2, "modifiers": []}]
    assert eng.reprice(order, note) == (5.0 if away else 4.4)


def test_semua_bungkus_still_covers_a_drink_with_its_own_note():
    eng = branches.engine("bistro").order_engine
    order = [{"name": "Teh O Ais", "qty": 1, "price": 2.2, "modifiers": ["kurang manis"]},
             {"name": "Teh Tarik", "qty": 1, "price": 2.0, "modifiers": ["minum sini"]}]
    assert eng.reprice(order, "semua bungkus") == 2.5 + 2.0     # the one to drink here stays at the table price


# ── words ──

@pytest.mark.parametrize("said,read", [("milo tabur satu", "milo ais tabur satu"), ("milo dinosaur satu", "milo ais tabur satu"),
                                       ("roti kosong dua", "roti canai dua"), ("roti bakar kosong satu", "roti bakar kosong satu")])
def test_slang_names(said, read):
    assert branches.engine("bistro").brain.hearing.fix(said) == read


@pytest.mark.parametrize("words,away", [("bawak balik", True), ("bawa pulang", True), ("plastik", True), ("ikat tepi", True),
                                        ("tak nak plastik", False), ("tak bungkus", False), ("minum sini", False)])
def test_takeaway_words(words, away):
    assert branches.engine("bistro").order_engine.takeaway_said(words) is away


def test_satu_lagi_after_a_suggestion_is_one_more_of_the_last_drink():
    new, total, _ = run("sek6", "satu lagi", ai({"op": "add", "item": "teh o limau ais", "qty": 1, "notes": []}),
                        [{"name": "Teh O Ais", "qty": 1, "price": 2.2, "modifiers": []}])
    assert lines(new) == [("Teh O Ais", 2, (), 2.2)]


def test_satu_lagi_keeps_a_bungkus_drink_bungkus():
    new, _, _ = run("bistro", "satu lagi", ai({"op": "add", "item": "teh tarik", "qty": 1, "notes": []}), TT_AWAY)
    assert lines(new) == [("Teh Tarik", 2, ("bungkus",), 2.8)]


def test_satu_lagi_is_not_a_yes_to_a_suggestion():
    w = branches.engine("sek6").waiter
    assert not w.says_yes("satu lagi", {"offer": "teh o limau ais", "trigger": "teh o ais"})
    assert w.says_yes("ok satu lagi", {"offer": "teh o limau ais", "trigger": "teh o ais"})


def test_no_jumbo_at_a_shop_without_jumbo_drinks():
    new, total, data = run("sek6", "teh o ais jumbo satu", ai({"op": "add", "item": "teh o ais", "qty": 1, "notes": ["jumbo"]}))
    assert data["unmatched"] == ["teh o ais jumbo"]


# ── from the real-AI check of 17 Dec ──

def test_ikan_bakar_is_not_ikan_goreng_with_a_note():
    new, _, data = run("bistro", "ikan bakar satu dengan teh ais",
                       ai({"op": "add", "item": "ikan goreng", "qty": 1, "notes": ["bakar"]}, {"op": "add", "item": "teh ais", "qty": 1, "notes": []}))
    assert lines(new) == [("Teh Ais", 1, (), 2.5)] and "ikan bakar" in data["unmatched"]


def test_kuah_kari_asing_keeps_asing():
    new, _, _ = run("bistro", "roti canai kosong dua, kuah kari asing",
                    ai({"op": "add", "item": "roti canai", "qty": 2, "notes": ["kosong", "kuah kari"]}))
    assert lines(new) == [("Roti Canai", 2, ("kosong", "kuah kari asing"), 1.7)]


def test_jumbo_dropped_by_the_ai_at_a_shop_without_jumbo_is_said_not_on_the_menu():
    new, _, data = run("sek6", "teh o ais jumbo satu", ai({"op": "add", "item": "teh o ais", "qty": 1, "notes": []}))
    assert new == [] and data["unmatched"] == ["teh o ais jumbo"]          # never a normal one in its place


def test_sirap_bandung_without_ais_where_only_the_ais_one_is_sold():
    new, _, data = run("sek6", "air sirap bandung satu", ai(unmatched=["sirap bandung"]))
    assert lines(new) == [("Sirap Bandung Ais", 1, (), new[0]["price"])] and data["unmatched"] == []


def test_lima_ais_after_a_dish_is_limau_ais_not_five_of_the_dish():
    new, _, _ = run("bistro", "nasi goreng kampung satu dengan lima ais",
                    ai({"op": "add", "item": "nasi goreng kampung", "qty": 1, "notes": []}, {"op": "add", "item": "limau ais", "qty": 1, "notes": []}))
    assert [(l["name"], l["qty"]) for l in new] == [("Nasi Goreng Kampung", 1), ("Limau Ais", 1)]


def test_dua_keping_satu_banjir_is_two_roti_one_banjir():
    new, _, _ = run("bistro", "roti canai dua keping, satu banjir",
                    ai({"op": "add", "item": "roti canai", "qty": 2, "notes": ["banjir"]}))
    assert lines(new) == [("Roti Canai", 1, (), 1.7), ("Roti Canai", 1, ("banjir",), 1.7)]


def test_the_ai_is_told_the_bungkus_price():
    assert "teh tarik (2.00, bungkus 2.80)" in branches.engine("bistro").brain._MENU_BLOCK
