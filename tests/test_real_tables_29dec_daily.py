"""Real tables on 29 Dec (daily check), replayed with the AI's own answers."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


def menu(shop):
    return branches.engine(shop).order_engine.MENU


NAAN = [s for s in SHOPS if "naan cheese garlic" in menu(s)]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("nescafei 1", "nescafe ais 1"), ("roti canai kau kambing", "roti canai kuah kambing"), ("nescafe ais kau satu", "nescafe ais kau satu"),
    ("char kuetiau", "kuey teow goreng"), ("extra jasmanga satu", "extra joss mangga satu"), ("holek ais satu", "horlicks ais satu"),
    ("air satu beli ais satu", "air satu barli ais satu"), ("nak beli ais kosong", "nak beli ais kosong"),
    ("flash sharing satu", "fresh orange satu"), ("bye nasi lemak", "bagi nasi lemak"), ("sekurang ais", "kurang ais"),
])
def test_heard(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", NAAN)
def test_the_naan_with_its_cheese(shop):                                     # Bistro T85, Signature T29
    moz = next(k for k in menu(shop) if k in ("naan mozzarella cheese", "naan mozzerella cheese"))
    r, _ = turn(shop, "nancy mozzarella satu teh tarik satu", {"ops": [A("naan cheese"), A("teh tarik")]})
    assert got(r) == [(moz, 1, []), ("teh tarik", 1, [])]
    r, _ = turn(shop, "nan garlic cheese", {"ops": [A("naan garlic", 1, "cheese")]})
    assert [(n, q) for n, q, _ in got(r)] == [("naan cheese garlic", 1)]
    for said, item in (("nancy satu", "naan cheese"), ("naan garlic satu", "naan garlic")):
        r, _ = turn(shop, said, {"ops": [A(item)]})
        assert got(r) == [(item, 1, [])]


@pytest.mark.parametrize("shop", SHOPS)
def test_what_is_written_is_not_called_missing(shop):                        # Bistro T20
    r, _ = turn(shop, "Maggi goreng besar", {"ops": [A("maggi goreng", 1, "besar")], "unmatched": ["maggie goreng besar"]})
    assert got(r) == [("maggi goreng", 1, ["besar"])] and "tak ada" not in r["text"]
    r, _ = turn(shop, "maggi goreng satu pizza satu", {"ops": [A("maggi goreng")], "unmatched": ["pizza"]})
    assert "pizza tak ada" in r["text"].lower()


@pytest.mark.parametrize("shop", SHOPS)
def test_taken_back_in_the_same_sentence(shop):                              # Signature T47
    r, _ = turn(shop, "roti sardin bungkus satu oh sorry sorry batalkan sorry", {"ops": [A("roti sardin", 1, "bungkus")]})
    assert got(r) == []
    r, _ = turn(shop, "cancel teh ais roti sardin satu", {"ops": [A("roti sardin")]})
    assert got(r) == [("roti sardin", 1, [])]


def test_less_is_written_once():                                             # Bistro T87: sent "kurang, ais kurang"
    r, _ = turn("bistro", "ko ais kurang", {"ops": [{"op": "note", "item": "ais kosong", "notes": ["kurang", "ais kurang"]}]},
                [line("bistro", "ais kosong")])
    assert got(r) == [("ais kosong", 1, ["ais kurang"])]


@pytest.mark.parametrize("shop", SHOPS)
def test_menu_and_talk(shop):                                                # Bistro T74, Signature T25, T29
    answer = branches.engine(shop).brain.MENU_ANSWER
    for said in ("nana menu dia", "menu apa yang ada hari ini"):
        r, _ = turn(shop, said, {"intent": "question", "answer": "Maaf, saya tak pasti. Boleh tanya staf kami."})
        assert r["text"] == answer, said
    r, _ = turn(shop, "aku nak tau gila roti canai satu", {"ops": [A("roti canai")], "unmatched": ["tau gila"]})
    assert got(r) == [("roti canai", 1, [])] and "gila" not in r["text"]
    r, _ = turn(shop, "french toast", {"noise": ["french toast"], "intent": "unclear"})
    assert "french toast tak ada" in r["text"].lower()
