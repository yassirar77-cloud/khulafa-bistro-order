"""Real tables of 24 Dec, the whole day: what was heard wrong, counted wrong or answered wrong."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,read", [
    ("nasi putih 20 ekor 2", "nasi putih 2 sup ekor 2"),
    ("roti tolong", "roti telur"), ("maggi goreng tolong mata satu", "maggi goreng telur mata satu"),
    ("ao ais tersebawang", "teh o ais tosai bawang"), ("teh o i story bawang", "teh o ais tosai bawang"),
    ("telur dadar 1 deoi satu", "telur dadar 1 teh o ais satu"),
    ("bagi tewas satu ais 1 meg is sup tak mahu sayur", "bagi teh o ais satu maggi sup tak mahu sayur"),
    ("tehy 1 magistup tak mahu sayur 1", "teh ais 1 maggi sup tak mahu sayur 1"),
    ("saya nak ada kopi bruce", "saya nak ada bru coffee"), ("order kopi buuk kurang manis", "order bru coffee kurang manis"),
    ("blue coffee kurang manis", "bru coffee kurang manis"), ("bro coffee kurang manis", "bru coffee kurang manis"),
    ("roti canai banjir keluar kari ayam", "roti canai banjir kuah kari ayam"), ("keluar tak nak banjir", "kuah tak nak banjir"),
    ("lambat belacan satu", "sambal belacan satu"),
    ("dengan Indomie telur mata satu", "dengan indomee goreng dengan telur mata satu"),
])
def test_heard_as_it_was_said(shop, said, read):
    assert branches.engine(shop).brain.hearing.fix(said).lower() == read


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["roti canai tolong cepat", "roti tolong bungkus", "bro nak teh ais", "saya nak keluar kejap", "nasi putih 20",
                                  "lambat lagi ke", "tolong bagi roti canai"])
def test_ordinary_words_stay(shop, said):
    assert branches.engine(shop).brain.hearing.fix(said).lower() == said


@pytest.mark.parametrize("said,ops,want", [
    ("nescafe tarik nescafe tarik kurang manis", [A("nescafe tarik", 2, "kurang manis")], [("nescafe tarik", 1, ["kurang manis"])]),
    ("nescafe tarik kurang manis 1 dy 1", [A("nescafe tarik", 2, "kurang manis")], [("nescafe tarik", 1, ["kurang manis"])]),
    ("ais kosong dengan ais kosong 2", [A("ais kosong"), A("ais kosong", 2)], [("ais kosong", 2, [])]),
    ("ais kosong dengan ais kosong 2 dengan telur mata satu", [A("ais kosong"), A("ais kosong", 2), A("telur mata")],
     [("ais kosong", 2, []), ("telur mata", 1, [])]),
    ("nescafe tarik dua", [A("nescafe tarik", 2)], [("nescafe tarik", 2, [])]),
    ("teh ais satu teh ais satu", [A("teh ais", 2)], [("teh ais", 2, [])]),
    ("teh ais satu dengan teh ais dua kurang manis", [A("teh ais"), A("teh ais", 2, "kurang manis")],
     [("teh ais", 1, []), ("teh ais", 2, ["kurang manis"])]),
])
def test_how_many_was_meant(said, ops, want):
    r, _ = turn("signature", said, {"ops": ops})
    assert got(r) == want


T62 = "kosong dua maggi goreng tolong mata satu indomie goreng 1"


def test_kosong_at_the_start_belongs_to_the_ice():
    ai = {"ops": [A("maggi goreng telur mata", 2, "kosong"), A("indomee goreng")]}
    r, _ = turn("signature", T62, ai)
    assert sorted(got(r)) == [("ais kosong", 2, []), ("indomee goreng", 1, []), ("maggi goreng telur mata", 1, [])]
    r, _ = turn("signature", T62, ai, order=[line("signature", "ais kosong", 2)])
    assert sorted(got(r)) == [("ais kosong", 2, []), ("indomee goreng", 1, []), ("maggi goreng telur mata", 1, [])]


@pytest.mark.parametrize("said", ["menu", "menu menu", "menu-menu menu menu", "tunjuk minum", "tunjuk menu"])
def test_the_word_menu_alone_is_asking_for_it(said):
    r, _ = turn("signature", said, {"intent": "other"})
    assert "staf" in r["text"] and got(r) == []


def test_talk_between_customers_is_not_a_missing_dish():
    r, _ = turn("bistro", "Teh ais satu mummy nak air apa", {"ops": [A("teh ais")], "unmatched": ["air apa"]})
    assert got(r) == [("teh ais", 1, [])] and "tak ada dalam menu" not in r["text"]


def test_semua_is_not_a_note_for_the_order():
    r, _ = turn("signature", "mee goreng daging tak nak manis semua", {"ops": [A("mee goreng daging", 1, "tak nak manis")], "order_note": "semua"})
    assert not r.get("order_note")


def test_no_air_apa_even_when_the_ai_writes_only_air():
    r, _ = turn("bistro", "Teh ais satu mummy nak air apa", {"ops": [A("teh ais")], "unmatched": ["air"]})
    assert "tak ada dalam menu" not in r["text"]


def test_sambal_goes_on_the_food_not_on_the_juice():
    r, _ = turn("sek6", "lambat belacan satu telur dadar 1 teh o ais satu",
                {"ops": [A("telur dadar"), A("teh o ais", 1, "sambal belacan")]})
    assert got(r) == [("telur dadar", 1, ["sambal belacan"]), ("teh o ais", 1, [])]
