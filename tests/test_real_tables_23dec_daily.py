"""Real tables on 23 Dec (daily check), replayed with the AI's own answers."""
import pytest

import brain
import branches
import speech_guard
from tests.test_real_tables_16dec_evening import SHOPS, got, turn


def add(item, *notes):
    return {"op": "add", "item": item, "qty": 1, "notes": list(notes)}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("nescafe oi", "nescafe o ais"), ("cafe oi", "nescafe o ais"), ("mas cafe o ais", "nescafe o ais"),   # Sek 6 T20
    ("tambah extras anggo", "tambah extra joss angur"),                                                    # Sek 6 T36
    ("tehyi", "teh ais"),                                                                                  # Vista T27
    ("nescafe ais", "nescafe ais"), ("ali cafe o ais", "ali cafe o ais"),                                  # left alone
])
def test_mishearings_of_23_dec(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop,said,ai", [
    ("bistro", "nak tengok menu", {"intent": "question", "answer": "Boleh! Saya hantar menu penuh ke meja tu ya."}),
    ("signature", "ada menu ke", {"intent": "other"}),
    ("signature", "saya tak tahu nak pilih apa bagilah menu",
     {"intent": "question", "answer": "Boleh saya bawa menu fizikal atau cadangkan beberapa popular?"}),
])
def test_asking_for_the_menu_is_answered_and_nothing_is_promised(shop, said, ai):
    r, _ = turn(shop, said, ai)
    assert r["text"] == brain.MENU_ANSWER and got(r) == []


@pytest.mark.parametrize("said,ai", [
    ("Nak bayar nak bayar", {"intent": "other"}),
    ("Bayar dekat sini tak boleh ke", {"intent": "question", "answer": "Boleh bayar dekat sini, tunai atau kad."}),
])
def test_paying_is_at_the_counter(said, ai):
    r, _ = turn("signature", said, ai)
    assert r["text"] == brain.PAY_ANSWER


def test_an_order_with_the_word_menu_is_still_an_order():
    r, _ = turn("bistro", "nak menu roti canai satu", {"ops": [add("roti canai")]})
    assert got(r) == [("roti canai", 1, [])]


@pytest.mark.parametrize("said", ["apa kau ada", "apa yang ada"])
def test_what_do_you_have_gets_the_bestsellers(said):
    r, _ = turn("signature", said, {"intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."})
    assert "Bestseller" in r["text"]


@pytest.mark.parametrize("shop,said,ops,want", [
    ("bistro", "Milo ais telur separuh masak cili potong", [add("milo ais"), add("telur 1/2 masak", "cili", "potong")],
     [("milo ais", 1, []), ("telur 1/2 masak", 1, ["cili potong"])]),
    ("sek6", "tambah extras anggo", [add("extra joss angur", "tambah extras")], [("extra joss angur", 1, [])]),
    ("bistro", "Teh O ais mangkuk satu", [add("teh o ais")], [("teh o ais", 1, ["mangkuk"])]),
])
def test_notes_of_23_dec(shop, said, ops, want):
    r, _ = turn(shop, said, {"ops": ops})
    assert got(r) == want


def test_a_table_number_is_not_something_she_missed():
    r, _ = turn("bistro", "Teh O ais satu meja 62", {"ops": [add("teh o ais")], "order_note": "meja 62", "noise": ["meja 62"]})
    assert "sekali lagi" not in r["text"] and "meja 62" in r["text"]


def test_a_dirty_word_is_never_read_back():
    r, _ = turn("bistro", "Ayam goreng tahi", {"unmatched": ["Ayam goreng tahi"], "intent": "unclear"})
    assert "tahi" not in speech_guard.clean_reply(r)["text"].lower()
