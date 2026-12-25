"""What real tables said on 25 Dec 2026 and what Aisha got wrong, replayed at all five shops."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, line, turn


def menu(shop):
    return branches.engine(shop).order_engine.MENU


def yes():
    return {"ops": [], "answer_to_aisha": "yes"}


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("teh ois limau", "teh o ais limau"), ("teh o ic lemon", "teh o ais lemon"), ("teh oic satu", "teh o ais satu"),
    ("roti ais kurang manis", "teh ais kurang manis"), ("saya nak order k ais kurang manis", "saya nak order teh ais kurang manis"),
    ("kis kurang manis", "teh ais kurang manis"), ("dapati satu", "capati satu"), ("harley ais 1", "horlicks ais 1"),
    ("orly ais 1", "horlicks ais 1"), ("horli ais satu", "horlicks ais satu"), ("group coffee kurang manis satu", "bru coffee kurang manis satu"),
    ("mancis ayam kenduri 1", "naan cheese ayam tandoori 1"), ("teh 1 buah manis", "teh 1 kurang manis"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("same", ["teh ais", "teh o ais", "roti canai satu", "kami dapati kedai tutup", "ada kenduri esok",
                                  "teh tarik satu", "barli ais 1", "teh o"])
def test_heard_left_alone(shop, same):
    assert branches.engine(shop).brain.hearing.fix(same) == same


def offered(name):
    return {"offer": {"offer": name, "mode": "add", "qty": 1, "guess": True}}


@pytest.mark.parametrize("shop", SHOPS)
def test_a_full_name_after_did_you_mean_is_written(shop):
    r, _ = turn(shop, "teh o limau ais teho limau ais", yes(), state=offered("teh o limau"))
    assert got(r) == [("teh o limau ais", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_a_real_yes_adds_it_once(shop):
    r, _ = turn(shop, "ya teh o ais", yes(), state=offered("teh o ais"))
    assert got(r) == [("teh o ais", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_a_dish_already_ordered_is_not_doubled(shop):
    r, _ = turn(shop, "teh o ais satu", yes(), [line(shop, "teh o ais")], {"awaiting": "confirm"})
    assert got(r) == [("teh o ais", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_one_ais_is_one_drink(shop):
    r, _ = turn(shop, "nescafe tarik ais kosong", add("nescafe c ais", "ais kosong"))
    want = ("nescafe tarik", 1, []) if "nescafe tarik" in menu(shop) else ("nescafe", 1, ["tarik"])
    assert got(r) == [want, ("ais kosong", 1, [])]
    r, _ = turn(shop, "teh ais ais kosong", add("teh ais", "ais kosong"))
    assert got(r) == [("teh ais", 1, []), ("ais kosong", 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_not_this_but_that(shop):
    a = {"ops": [{"op": "remove", "item": "nescafe c ais"}, {"op": "note", "item": "nescafe c ais", "notes": ["tarik panas"]}]}
    r, _ = turn(shop, "bukan nescafe ais nescafe tarik panas", a, [line(shop, "roti canai"), line(shop, "nescafe c ais")])
    names = [(n, q) for n, q, _ in got(r)]
    assert names[0] == ("roti canai", 1) and len(names) == 2
    assert names[1][0] in ("nescafe tarik", "nescafe") and "panas" in got(r)[1][2]


@pytest.mark.parametrize("shop", SHOPS)
def test_panas_alone_after_one_iced_drink(shop):
    r, _ = turn(shop, "panas", {"ops": []}, [line(shop, "roti canai"), line(shop, "nescafe ais")])
    assert [n for n, _, _ in got(r)] in (["roti canai", "nescafe panas"], ["roti canai", "nescafe"])
    r, _ = turn(shop, "panas", {"intent": "unclear"}, [line(shop, "teh ais"), line(shop, "milo ais")])
    assert [n for n, _, _ in got(r)] == ["teh ais", "milo ais"]


@pytest.mark.parametrize("shop", SHOPS)
def test_maggi_is_not_mee(shop):
    a = dict(add("mee goreng"), unmatched=["maggi baby"])
    r, _ = turn(shop, "maggi baby", a)
    assert [n for n, _, _ in got(r)] == ["maggi goreng"] and "tak ada" not in r["text"]
    r, _ = turn(shop, "mee goreng satu maggi goreng satu", add("mee goreng", "maggi goreng"))
    assert [n for n, _, _ in got(r)] == ["mee goreng", "maggi goreng"]


@pytest.mark.parametrize("shop", SHOPS)
def test_plain_teh_is_not_teh_o(shop):
    r, _ = turn(shop, "order teh satu", add("teh o"))
    if "teh" in menu(shop):
        return
    assert got(r) == [] and "Teh Tarik" in r["text"] and "Teh O" in r["text"]
    r, _ = turn(shop, "teh tarik satu", add("teh tarik"), state=r["state"])
    assert got(r) == [("teh tarik", 1, [])]
    r, _ = turn(shop, "roti canai satu teh satu", add("roti canai", "teh o"))
    assert got(r) == [("roti canai", 1, [])] and "Nak yang mana" in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_teh_o_is_still_teh_o(shop):
    for s in ("teh o satu", "teh o panas satu", "teho satu"):
        r, _ = turn(shop, s, add("teh o"))
        assert [n for n, _, _ in got(r)] in (["teh o"], ["teh o panas"]), s


@pytest.mark.parametrize("shop", SHOPS)
def test_a_price_repeated_is_not_an_order(shop):
    m = menu(shop)
    if "murtabak kambing" not in m:
        return
    p = int(m["murtabak kambing"]["price"])
    r, seen = turn(shop, f"murtabak kambing {p} dia kata saya nak milo ais satu", add("milo ais"))
    assert got(r) == [("milo ais", 1, [])]
    assert "murtabak" not in seen.split("milo ais")[0][-60:]
    r, _ = turn(shop, "roti canai 2 dia kata nak milo ais satu", {"ops": [
        {"op": "add", "item": "roti canai", "qty": 2, "notes": []}, {"op": "add", "item": "milo ais", "qty": 1, "notes": []}]})
    assert len(got(r)) >= 1


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["Saya tak pandai baca awak bacakan menu boleh",
                                    "Saya minta menu tapi diorang suruh minta dekat Aisyah menu tu Aisyah tak ada menu ke"])
def test_read_me_the_menu(shop, speech):
    r, _ = turn(shop, speech, {"intent": "other"})
    assert "Bestseller" in r["text"] and not r.get("quiet")


@pytest.mark.parametrize("shop", SHOPS)
def test_helo_menu(shop):
    r, _ = turn(shop, "helo menu", {"intent": "greeting"})
    assert "menu" in r["text"].lower()


@pytest.mark.parametrize("shop", SHOPS)
def test_tak_nak_gula_is_not_a_dish(shop):
    r, _ = turn(shop, "nanti ais tak nak gula tak nak ais", {"intent": "unclear"})
    assert "Gula" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
def test_the_right_drink_is_there_already_only_the_note_is_added(shop):
    if "nescafe tarik" in menu(shop):
        return
    a = {"ops": [{"op": "replace", "item": "nescafe", "with": "nescafe ais", "notes": ["panas", "tarik"]}]}
    order = [dict(line(shop, "nescafe"), modifiers=["tarik"]), line(shop, "ais kosong")]
    r, _ = turn(shop, "bukan nescafe ais nescafe tarik panas", a, order)
    assert [n for n, _, _ in got(r)] == ["nescafe", "ais kosong"]
    assert set(got(r)[0][2]) == {"tarik", "panas"}
