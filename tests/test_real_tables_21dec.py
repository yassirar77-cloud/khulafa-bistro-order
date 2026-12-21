"""The real tables of 21 Dec 2026 (Malaysia), after the no-cashier-screen warning went live."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tambah mahu teh tereh 1", "tambah mahu teh tarik 1"),          # Jakel T11
    ("maggi goreng double ha tewas mangkuk", "maggi goreng double ha teh o ais mangkuk"),   # Bistro T32
])
def test_what_the_phone_wrote_is_put_right(shop, heard, really):
    assert fix(shop, heard) == really


def test_teh_tereh_is_teh_tarik_not_a_guess():
    """Jakel T11: "teh tereh" was refused, and Aisha asked "Maksud awak Tambah Nasi?"."""
    r, _ = turn("jakel", "tambah mahu teh tereh 1", {"ops": [{"op": "add", "item": "teh tarik", "qty": 1, "notes": []}]})
    assert got(r) == [("teh tarik", 1, [])]
    assert "Maksud" not in r["text"]


def test_a_dish_after_noise_is_written():
    """Bistro T02: "high school song roti canai" - the AI set the first words aside as noise and wrote nothing,
    and Aisha asked "Roti Canai atau Roti Kaya?" for a Roti Canai said word for word."""
    r, _ = turn("bistro", "high school song roti canai", {"ops": [], "intent": "unclear", "noise": ["high school song"]})
    assert got(r) == [("roti canai", 1, [])]
    assert "Maksud" not in r["text"]


def test_talk_that_names_a_dish_among_other_words_is_not_written():
    r, _ = turn("bistro", "semalam abang makan roti canai kat rumah", {"ops": [], "intent": "other"})
    assert got(r) == []


def test_maggi_said_is_not_written_as_mee():
    """Jakel T11: "Maggi goreng ayam telur separuh masak" written as Mee Goreng Ayam Telur Mata (another noodle,
    and a fried egg instead of a half-boiled one)."""
    r, _ = turn("jakel", "Maggi goreng ayam telur separuh masak",
                {"ops": [{"op": "add", "item": "mee goreng ayam telur mata", "qty": 1,
                          "notes": ["separuh masak", "telur separuh"]}]})
    assert got(r) == [("maggi goreng ayam", 1, ["telur separuh masak"])]


def test_mee_said_is_still_mee():
    r, _ = turn("jakel", "mee goreng ayam telur mata", {"ops": [{"op": "add", "item": "mee goreng ayam telur mata",
                                                                  "qty": 1, "notes": []}]})
    assert got(r) == [("mee goreng ayam telur mata", 1, [])]


@pytest.mark.parametrize("speech,ai", [
    ("Nak tengok order", {"ops": [], "intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."}),
    ("Apa ulang semula", {"ops": [], "intent": "other"}),                         # Bistro T60
    ("order saya apa", {"ops": [], "intent": "question", "answer": "Maaf, saya tak pasti."}),
    ("boleh check order", {"ops": [], "intent": "other"}),
])
def test_asking_to_hear_the_order_reads_it_back(speech, ai):
    """Sek 6 T51: "Nak tengok order" was answered "Maaf, saya tak pasti. Boleh tanya staf kami."; Bistro T60:
    "Apa ulang semula" got silence."""
    order = [line("bistro", "roti canai"), line("bistro", "teh tarik")]
    r, _ = turn("bistro", speech, ai, order=order)
    assert "tak pasti" not in r["text"]
    assert "Roti Canai" in r["text"] and "Teh Tarik" in r["text"]
    assert r["action"] == "readback"


def test_asking_to_hear_an_empty_order():
    r, _ = turn("bistro", "nak tengok order", {"ops": [], "intent": "question", "answer": "Maaf, saya tak pasti."})
    assert "Belum ada pesanan" in r["text"]
    assert r["action"] != "confirm_order"


def test_saying_order_is_not_asking_to_hear_it():
    r, _ = turn("bistro", "saya nak order", {"ops": [], "intent": "order"}, order=[line("bistro", "roti canai")])
    assert r["action"] != "readback"


def test_a_question_about_the_food_is_never_i_dont_know():
    """Bistro T88: "makanan apa yang singgi" (signature) - "Maaf, saya tak pasti"."""
    r, _ = turn("bistro", "makanan apa yang singgi",
                {"ops": [], "intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."})
    assert "tak pasti" not in r["text"]
    assert got(r) == []


def test_a_question_about_something_else_may_go_to_the_staff():
    r, _ = turn("bistro", "password wifi apa",
                {"ops": [], "intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."})
    assert "staf" in r["text"]
