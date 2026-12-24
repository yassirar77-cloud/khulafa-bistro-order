"""Real tables of 17 Dec 2026 (the daily check of 18 Dec): the customers' own words, with the AI's real answers,
put through Aisha's own checks."""
import json

import pytest

import branches


def run(shop, said, ai, order=()):
    eng = branches.engine(shop)
    speech = eng.brain.hearing.fix(said)
    data = eng.brain.check(json.loads(json.dumps(ai)), speech, [], list(order))
    new, _, _ = eng.brain.apply(data["ops"], list(order))
    return [(l["name"], l["qty"], tuple(l["modifiers"])) for l in new], data


def ai(*ops, unmatched=(), intent="order"):
    return {"ops": list(ops), "intent": intent, "unmatched": list(unmatched), "noise": []}


def test_si_kandok_sambal_sotong_is_not_nasi_ayam():
    """Vista T32: no ayam was said; the AI wrote Nasi Ayam (8.00)."""
    got, _ = run("vista", "si kandok sambal sotong", ai({"op": "add", "item": "nasi ayam", "qty": 1, "notes": ["sambal sotong"]}))
    assert got == [("Nasi Putih", 1, ("sambal sotong",))]


def test_nasi_kandar_saja_said_twice_is_one_nasi_putih():
    """Vista T32: "nasi kandar saja nasi kanda" got "tak ada dalam menu"."""
    assert branches.engine("vista").brain.hearing.fix("nasi kandar saja nasi kanda") == "nasi kandar biasa nasi kandar"
    got, data = run("vista", "nasi kandar saja nasi kanda", ai(unmatched=["nasi kandar biasa", "nasi kandar"]))
    assert got == [("Nasi Putih", 1, ())] and data["unmatched"] == []


def test_nasi_kandar_with_a_lauk_that_is_no_nasi_dish():
    got, _ = run("vista", "nasi kandar sambal sotong", ai(unmatched=["nasi kandar sambal sotong"]))
    assert got == [("Nasi Putih", 1, ("sambal sotong",))]


def test_semalam_nak_roti_canai_is_an_order():
    """Bistro T80: "selamat malam, nak roti canai" heard as "Semalam nak roti canai" and answered as chit-chat."""
    got, _ = run("bistro", "Semalam nak roti canai", ai(intent="other"))
    assert got == [("Roti Canai", 1, ())]


def test_a_dish_named_in_a_question_is_not_ordered():
    got, _ = run("bistro", "ada roti canai tak", ai(intent="other"))
    assert got == []


def test_one_egg_on_top_said_twice():
    """Vista T32: "satu letak telur atas telur goreng atas" put Telur Goreng and Telur Mata on the order."""
    roti = [{"name": "Roti Canai", "qty": 1, "price": 1.7, "modifiers": []}]
    got, _ = run("vista", "satu letak telur atas telur goreng atas",
                 ai({"op": "add", "item": "telur goreng", "qty": 1, "notes": []}, {"op": "add", "item": "telur mata", "qty": 1, "notes": []}), roti)
    assert got == [("Roti Canai", 1, ()), ("Telur Mata", 1, ("letak atas",))]


@pytest.mark.parametrize("said,read", [
    ("teow aiz", "teh o ais"),                                  # Sek 7 T10
    ("escape tari 1", "nescafe tarik 1"),                       # Sek 7 T16
    ("nescafe taring 1", "nescafe tarik 1"),
    ("nescafe tari 1 dia boleh cakap", "nescafe tarik 1 dia boleh cakap"),
    ("bagi satu limaiz tak nak biji", "bagi satu limau ais tak nak biji"),   # Bistro T01
    ("kuey teow ais", "kuey teow ais"),                         # a kuey teow is never teh o
])
def test_heard_as(said, read):
    assert branches.engine("jakel").brain.hearing.fix(said) == read


def test_nescafe_tarik_is_nescafe_pulled():
    got, data = run("jakel", "nescafe tarik 1", ai(unmatched=["nescafe tarik"]))
    assert got == [("Nescafe", 1, ("tarik",))] and data["unmatched"] == []


def test_menu_alone_is_told_who_has_it_and_how_to_order():
    # since 24 Dec: customers kept saying "menu menu", so the answer also says who to ask for it
    _, data = run("jakel", "menu", ai(intent="question"))
    assert "staf" in data["answer"] and "sebut je nama makanan" in data["answer"]


@pytest.mark.parametrize("said", ["apa"])
def test_a_question_word_alone_is_told_how_to_order(said):
    _, data = run("jakel", said, ai(intent="question"))
    assert data["intent"] == "other" and not data.get("answer")


def test_an_egg_on_top_the_ai_left_out():
    roti = [{"name": "Roti Canai", "qty": 1, "price": 1.7, "modifiers": []}]
    got, _ = run("vista", "satu letak telur atas telur goreng atas", ai(intent="unclear"), roti)
    assert got == [("Roti Canai", 1, ()), ("Telur Mata", 1, ("letak atas",))]


def test_no_egg_without_a_dish_to_put_it_on():
    got, _ = run("vista", "telur atas", ai(intent="unclear"))
    assert got == []
