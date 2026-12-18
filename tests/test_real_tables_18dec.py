"""Bistro table 1 at 13:12 on 18 Dec 2026 (the owner's pasted log, and the server's record of that morning).
The customer asked for one teh o ais limau without seeds and one nasi kandar ayam, said it three times, and
Aisha sent 2 limau ais and 2 nasi goreng ayam. Replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, line, turn

LIMAU = {"op": "add", "item": "limau ais", "qty": 1, "notes": ["tak nak biji"]}
FRIED_RICE = {"op": "add", "item": "nasi goreng ayam", "qty": 1, "notes": []}


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


# ── the words as the phone wrote them ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("saya nak tiwas limau tak nak biji dengan nasi kanda ayam",
     "saya nak teh o ais limau tak nak biji dengan nasi kandar ayam"),
    ("natio ais limau dengan nasi kanda ayam", "nak teh o ais limau dengan nasi kandar ayam"),
    ("nasi kandak ikan satu", "nasi kandar ikan satu"),
    ("nateo ais satu", "nak teh o ais satu"),
])
def test_todays_mishearings_are_put_right(shop, heard, really):
    assert fix(shop, heard) == really


# ── the first sentence ──

def test_the_first_sentence_is_one_teh_o_limau_ais_and_one_nasi_ayam():
    said = "saya nak tiwas limau tak nak biji dengan nasi kanda ayam"
    r, shown = turn("bistro", said, {"ops": [LIMAU, FRIED_RICE], "unmatched": ["tiwas"]})
    assert "teh o ais limau" in shown and "nasi kandar ayam" in shown
    names = [n for n, _, _ in got(r)]
    assert "nasi ayam" in names and "nasi goreng ayam" not in names
    assert "tak ada dalam menu" not in r["text"]


def test_when_the_ai_reads_it_right_nothing_is_changed():
    said = "saya nak tiwas limau tak nak biji dengan nasi kanda ayam"
    right = {"ops": [{"op": "add", "item": "teh o limau ais", "qty": 1, "notes": ["tak nak biji"]}],
             "unmatched": ["nasi kandar ayam"]}
    r, _ = turn("bistro", said, right)
    assert got(r) == [("teh o limau ais", 1, ["tak nak biji"]), ("nasi ayam", 1, [])]


@pytest.mark.parametrize("shop,said,plate", [
    ("bistro", "nasi kandar ayam", "nasi ayam"),
    ("vista", "nasi kanda kambing", "nasi kambing"),
    ("sek6", "saya nak nasi kandar ikan", "nasi putih ikan"),
    ("jakel", "nasi kanda daging", "nasi daging"),
])
def test_nasi_kandar_is_never_written_as_fried_rice(shop, said, plate):
    dish = said.split()[-1]
    wrong = f"nasi goreng {dish}" if f"nasi goreng {dish}" in branches.engine(shop).MENU else "nasi goreng biasa"
    r, _ = turn(shop, said, add(wrong))
    assert [n for n, _, _ in got(r)] == [plate]


def test_a_drink_said_with_the_nasi_kandar_stays():
    r, _ = turn("bistro", "nasi kandar ayam dengan teh ais", add("nasi goreng ayam", "teh ais"))
    assert sorted(n for n, _, _ in got(r)) == ["nasi ayam", "teh ais"]


# ── the same thing said again ──

def test_saying_it_again_does_not_order_it_twice():
    order = [line("bistro", "limau ais", 1, ["tak nak biji"]), line("bistro", "nasi goreng ayam")]
    state = {"last_said": "saya nak teh o ais limau tak nak biji dengan nasi kandar ayam"}
    r, _ = turn("bistro", "natio ais limau dengan nasi kanda ayam", {"ops": [LIMAU], "unmatched": ["nasi kanda ayam"]},
                order, state)
    assert ("limau ais", 1, ["tak nak biji"]) in got(r)
    assert not any(q > 1 for _, q, _ in got(r))


def test_a_drink_written_again_with_its_old_request_is_the_one_already_ordered():
    order = [line("bistro", "limau ais", 1, ["tak nak biji"])]
    r, _ = turn("bistro", "limau ais", {"ops": [LIMAU]}, order)
    assert got(r) == [("limau ais", 1, ["tak nak biji"])] and "Dah ada dalam pesanan" in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_the_same_dish_said_twice_in_a_row_is_one_dish_and_she_says_how_to_add(shop):
    state = {}
    r, _ = turn(shop, "teh ais", add("teh ais"), [], state)
    r2, _ = turn(shop, "teh ais", add("teh ais"), r["order"], r["state"])
    assert got(r2) == [("teh ais", 1, [])]
    assert "Dah ada dalam pesanan: Teh Ais" in r2["text"] and "satu lagi" in r2["text"]
    r3, _ = turn(shop, "satu lagi", {"ops": []}, r2["order"], r2["state"])
    assert got(r3) == [("teh ais", 2, [])]


@pytest.mark.parametrize("said", ["teh ais satu lagi", "tambah teh ais", "dua teh ais", "teh ais 1"])
def test_more_asked_for_with_a_number_or_lagi_is_added(said):
    order = [line("bistro", "teh ais")]
    r, _ = turn("bistro", said, add("teh ais"), order, {"last_said": "teh ais"})
    assert sum(q for n, q, _ in got(r) if n == "teh ais") == 2


def test_a_different_dish_after_it_is_still_added():
    order = [line("bistro", "teh ais")]
    r, _ = turn("bistro", "roti canai", add("roti canai"), order, {"last_said": "teh ais"})
    assert sorted(n for n, _, _ in got(r)) == ["roti canai", "teh ais"]


# ── "nasi ayam goreng" ──

@pytest.mark.parametrize("shop", SHOPS)
def test_nasi_ayam_goreng_is_rice_with_fried_chicken_not_fried_rice(shop):
    menu = branches.engine(shop).MENU
    wrong = "nasi goreng ayam" if "nasi goreng ayam" in menu else "ayam goreng"
    r, _ = turn(shop, "nasi ayam goreng", add(wrong))
    assert got(r) == [("nasi ayam", 1, ["ayam goreng"])]


def test_nasi_goreng_ayam_said_that_way_is_fried_rice():
    r, _ = turn("bistro", "nasi goreng ayam", add("nasi goreng ayam"))
    assert got(r) == [("nasi goreng ayam", 1, [])]


def test_dua_nasi_ayam_goreng():
    r, _ = turn("bistro", "dua nasi ayam goreng", {"ops": [dict(FRIED_RICE, qty=2)]})
    assert got(r) == [("nasi ayam", 2, ["ayam goreng"])]


# ── a guess for a word that means nothing ──

def test_nasi_goreng_r_mugan_is_not_written_as_nasi_goreng_kampung():
    # Bistro, 10:48: "nasi goreng armuk", then "nasi goreng r mugan" - the AI wrote Nasi Goreng Kampung
    r, _ = turn("bistro", "nasi goreng r mugan", add("nasi goreng kampung"))
    assert got(r) == [] and "nasi goreng kampung" not in r["text"].lower()


@pytest.mark.parametrize("said,item", [
    ("goreng kampung", "nasi goreng kampung"),         # a word of the name left out: the AI may complete it
    ("telur telur bawang", "roti telur bawang"),
    ("tema salah satu tema salah", "tea masala"),      # sounds like it
    ("nasi goreng kampung makan sini", "nasi goreng kampung"),
    ("nasi goreng kampong", "nasi goreng kampung"),
])
def test_what_the_ai_may_still_settle(said, item):
    r, _ = turn("bistro", said, add(item))
    assert [n for n, _, _ in got(r)] == [item]


# ── small things from the same morning ──

def test_saya_nak_order_is_answered_with_what_would_you_like():
    r, _ = turn("bistro", "saya nak order", {"ops": []})
    assert r["audio_matches"] and "ask_order" in r["audio_matches"][0]["audio_path"]


def test_air_kosong_cepat_sikit_does_not_write_kosong_on_the_air_kosong():
    order = [line("bistro", "air kosong")]
    r, _ = turn("bistro", "Air kosong cepat sikit", {"ops": [], "order_note": "cepat sikit"}, order)
    assert got(r) == [("air kosong", 1, [])]


def test_nasi_ayam_goreng_said_after_nasi_ayam_is_written_on_that_plate():
    order = [line("bistro", "nasi ayam")]
    swap = {"ops": [{"op": "replace", "item": "nasi ayam", "with": "nasi goreng ayam"}]}
    r, _ = turn("bistro", "nasi ayam goreng", swap, order, {"last_said": "nak teh o ais limau dengan nasi kandar ayam"})
    assert got(r) == [("nasi ayam", 1, ["ayam goreng"])]


def test_dengan_is_not_written_on_the_nasi_kandar():
    r, _ = turn("bistro", "nasi kandar ayam goreng dengan teh o ais",
                {"ops": [{"op": "add", "item": "teh o ais", "qty": 1, "notes": []}], "unmatched": ["nasi kandar ayam goreng"]})
    assert sorted(got(r)) == [("nasi ayam", 1, ["ayam goreng"]), ("teh o ais", 1, [])]


# ── the customer's own name for the plate, and "nasi kandar" with no dish ──

def test_aisha_says_nasi_kandar_ayam_and_the_kitchen_gets_nasi_ayam():
    r, _ = turn("bistro", "nasi kandar ayam", {"ops": [], "unmatched": ["nasi kandar ayam"]})
    assert got(r) == [("nasi ayam", 1, [])] and r["order"][0]["said"] == "Nasi Kandar Ayam"
    assert "Nasi Kandar Ayam" in r["text"] and "Nasi Kandar Ayam" in r["speak"] and r["order"][0]["price"] == 8.0


def test_the_read_back_says_nasi_kandar_ayam_too():
    eng = branches.engine("bistro")
    r, _ = turn("bistro", "nasi kandar ayam dengan teh ais", add("nasi goreng ayam", "teh ais"))
    back = eng.waiter.before("dah", r["order"], r["state"])
    assert "Nasi Kandar Ayam" in back["text"] and back["speak"] == back["text"] and back["state"]["awaiting"] == "confirm"


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["nasi kandar", "nasi kanda", "saya nak nasi kandar satu"])
def test_nasi_kandar_with_no_dish_named_is_asked_about(shop, said):
    r, _ = turn(shop, said, {"ops": [], "unmatched": ["nasi kandar"]})
    assert got(r) == [] and r["speak"].startswith("Nasi kandar lauk apa?") and r["state"]["awaiting"] == "kandar"
    r2, shown = turn(shop, "ayam", {"ops": [], "unmatched": ["nasi kandar ayam"]}, r["order"], r["state"])
    assert got(r2) == [("nasi ayam", 1, [])] and "nasi kandar ayam" in shown


def test_the_answer_ayam_goreng_is_nasi_kandar_ayam_with_ayam_goreng():
    r, _ = turn("bistro", "ayam goreng", add("ayam goreng"), [], {"awaiting": "kandar"})
    assert got(r) == [("nasi ayam", 1, ["ayam goreng"])] and r["order"][0]["said"] == "Nasi Kandar Ayam"


def test_another_dish_instead_of_an_answer_is_just_ordered():
    r, _ = turn("bistro", "teh ais", add("teh ais"), [], {"awaiting": "kandar"})
    assert got(r) == [("teh ais", 1, [])]


def test_nasi_kandar_with_a_drink_keeps_the_drink_and_asks():
    r, _ = turn("bistro", "teh ais dengan nasi kandar", {"ops": add("teh ais")["ops"], "unmatched": ["nasi kandar"]})
    assert got(r) == [("teh ais", 1, [])] and "lauk apa" in r["speak"]


def test_nasi_kandar_biasa_is_still_plain_rice():
    r, _ = turn("vista", "nasi kandar biasa", {"ops": [], "unmatched": ["nasi kandar biasa"]})
    assert got(r) == [("nasi putih", 1, [])]


def test_satu_lagi_after_a_nasi_kandar_is_two_on_the_same_line():
    r, _ = turn("bistro", "nasi kandar ayam", {"ops": [], "unmatched": ["nasi kandar ayam"]})
    r2, _ = turn("bistro", "satu lagi", {"ops": []}, r["order"], r["state"])
    assert got(r2) == [("nasi ayam", 2, [])] and "Nasi Kandar Ayam, jadi 2" in r2["text"]


# ── words that are never written, shown or said (Bistro, 14:58: "masukkan ganja customer" went on a limau ais) ──

def test_ganja_said_with_a_drink_is_not_written_and_the_drink_is_kept():
    said = "dengan lima ais tak nak biji namanya dengan masukkan ganja customer"
    r, _ = turn("bistro", said, {"ops": [{"op": "add", "item": "limau ais", "qty": 1,
                                         "notes": ["tak nak biji", "masukkan ganja customer"]}]})
    assert got(r) == [("limau ais", 1, ["tak nak biji"])]
    assert "ganja" not in r["text"].lower() and "Limau Ais" in r["text"]


@pytest.mark.parametrize("words", [
    "ganja", "letak dadah sikit", "syabu", "air ketum", "pil kuda", "heroin", "kokain", "weed", "ecstasy",
    "racun", "ludah dalam air", "kencing", "bodohnya", "pukimak", "keling", "tetek", "f*ck", "babi", "bir",
])
def test_words_that_are_blocked(words):
    import speech_guard
    assert speech_guard.bad(words)
    clean = speech_guard.clean_reply({"text": f"Okey. Nota: {words}. Ada lagi?", "order_note": words,
                                      "order": [{"name": "Teh Ais", "qty": 1, "modifiers": [words, "kurang manis"]}]})
    assert words not in clean["text"] and clean["order_note"] is None
    assert clean["order"][0]["modifiers"] == ["kurang manis"]


@pytest.mark.parametrize("words", [
    "tak nak biji", "pedas gila", "ais batu lebih", "kurang manis", "kuah banjir", "coke", "cendawan lebih",
    "tak nak ais", "bungkus", "telur mata garing", "roti bom", "potong empat", "untuk budak tak pedas",
])
def test_ordinary_requests_are_not_blocked(words):
    import speech_guard
    assert not speech_guard.bad(words)


@pytest.mark.parametrize("shop", SHOPS)
def test_no_menu_item_and_no_line_of_aisha_is_blocked(shop):
    import speech_guard
    eng = branches.engine(shop)
    assert [k for k in eng.MENU if speech_guard.bad(k)] == []
    assert [c for c, v in eng.waiter.CLIPS.items() if speech_guard.bad(v.get("text"))] == []


# ── "fresh oren" (Bistro, 15:00, said four times and refused by the no-guess rule) ──

@pytest.mark.parametrize("said", ["saya nak fresh oren", "signa fresh oren", "saya nak minum fresh fresh oren kelas jambor",
                                  "fresh oreng satu"])
def test_fresh_oren_is_fresh_orange(said):
    r, _ = turn("bistro", said, add("fresh orange"))
    assert [n for n, _, _ in got(r)] == ["fresh orange"]
