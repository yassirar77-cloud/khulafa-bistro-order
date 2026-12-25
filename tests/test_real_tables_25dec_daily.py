"""Real tables on 25 Dec (daily check), what the day's own fixes did not cover yet."""
import pytest

from tests.test_real_tables_16dec_evening import SHOPS, got, line, turn


def A(item, qty=1, *notes):
    return {"op": "add", "item": item, "qty": qty, "notes": list(notes)}


YES = {"intent": "order", "answer_to_aisha": "yes"}


def upgrade(shop, said, answer=YES):
    r, _ = turn(shop, "nak teh ais", {"ops": [A("teh ais")]})
    if "jumbo" not in r["text"]:
        pytest.skip("no jumbo offered at this shop")
    return turn(shop, said, answer, [line(shop, "teh ais")], r["state"])[0]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["Nak teh ais satu", "satu", "teh ais"])
def test_the_first_drink_again_is_no_yes_to_the_jumbo(shop, said):           # Bistro T74, T27
    r = upgrade(shop, said)
    assert got(r) == [("teh ais", 1, [])] and "Boleh cakap" not in r["text"]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said", ["ya", "boleh", "nak", "nak jumbo satu", "ok teh ais jumbo", "upgrade teh ais tu", "boleh satu"])
def test_a_real_yes_still_upgrades(shop, said):
    assert got(upgrade(shop, said)) == [("teh ais jumbo", 1, [])]


def test_nipis_is_written():                                                 # Bistro T09
    r, _ = turn("bistro", "Nescafe O nipis kurang manis satu panas", {"ops": [A("nescafe o", 1, "kurang manis", "panas")]})
    assert got(r) == [("nescafe o", 1, ["nipis", "kurang manis", "panas"])]
    r, _ = turn("bistro", "Nescafe O nipis kurang manis panas satu", {"intent": "order"}, [line("bistro", "nescafe o", 1, ["kurang manis"])])
    assert got(r) == [("nescafe o", 1, ["kurang manis", "nipis"])]
    r, _ = turn("bistro", "teh o limau nipis satu", {"ops": [A("teh o limau")]})
    assert got(r) == [("teh o limau", 1, [])]
    r, _ = turn("bistro", "gula nipis", {"unmatched": ["gula nipis"], "intent": "unclear"})
    assert "tak ada dalam menu" not in r["text"]


def test_roti_nancy_is_naan_cheese():                                        # Bistro T44
    said = "roti canai dua maggi goreng tak nak pedas satu lepas tu bungkus roti canai roti nancy dua itu jah"
    r, _ = turn("bistro", said, {"ops": [A("roti canai", 2), A("maggi goreng", 1, "tak pedas")], "unmatched": ["roti naan cheese"]})
    assert "tak ada dalam menu" not in r["text"]
    assert [(n, q) for n, q, _ in got(r)] == [("roti canai", 2), ("maggi goreng", 1), ("naan cheese", 2)]


def test_air_laici_ais_is_lychee_ais():                                      # Bistro T84
    r, _ = turn("bistro", "air laici aislimat", {"unmatched": ["air lychee ais"], "intent": "order"})
    assert got(r) == [("lychee ais", 1, [])] and "tak ada" not in r["text"]


def test_a_dish_we_lack_is_still_told():
    r, _ = turn("bistro", "air kelapa bakar satu", {"unmatched": ["air kelapa bakar"], "intent": "order"})
    assert got(r) == [] and "tak ada dalam menu" in r["text"]


THREE = ["teh ais", "milo ais", "teh tarik"]


def test_reading_the_order_out_again_does_not_double_it():                   # Bistro T70
    ai = {"ops": [A(n) for n in THREE] + [A("teh khulafa")]}
    r, _ = turn("bistro", "air teh tarik teh ais milo ais teh khulafa", ai, [line("bistro", n) for n in THREE])
    assert got(r) == [(n, 1, []) for n in THREE + ["teh khulafa"]]
    r, _ = turn("bistro", "teh ais satu milo ais satu teh tarik satu lagi", {"ops": [A(n) for n in THREE]}, [line("bistro", n) for n in THREE])
    assert got(r) == [(n, 2, []) for n in THREE]


def test_the_only_dish_named_at_betul_is_not_a_second_one():                 # Bistro T26
    order = [line("bistro", "bru coffee", 1, ["kurang manis"])]
    r, _ = turn("bistro", "petani bro kopi satu", {"ops": [A("bru coffee")]}, order, {"awaiting": "confirm"})
    assert got(r) == [("bru coffee", 1, ["kurang manis"])] and "Boleh cakap" not in r["text"] and r.get("action") != "confirm"
    r, _ = turn("bistro", "bru coffee satu lagi", {"ops": [A("bru coffee")]}, order, {"awaiting": "confirm"})
    assert sum(q for _, q, _ in got(r)) == 2


def test_a_note_is_not_written_twice():                                      # Bistro T83
    ai = {"ops": [{"op": "note", "item": "maggi goreng", "qty": None, "notes": ["untuk budak", "tak pedas"]}]}
    r, _ = turn("bistro", "maggie goreng baby", ai, [line("bistro", "maggi goreng", 1, ["untuk budak, tak pedas"])])
    assert got(r) == [("maggi goreng", 1, ["untuk budak, tak pedas"])]


def test_pedas_is_a_request_not_a_missing_dish():                            # Signature T30
    r, _ = turn("signature", "kalau Maggi goreng pedas dengan Maggi goreng biasa sama harga ke",
                {"intent": "question", "answer": "Maggi goreng pedas tidak ada dalam menu. Maggi goreng biasa RM6.30."})
    assert r["text"] == "Maggi goreng boleh minta pedas, harga sama. Maggi goreng biasa RM6.30."


def test_bru_coffee_said_again_is_known():                                   # Bistro T26: "boleh cakap sekali lagi" twice
    r, _ = turn("bistro", "bru coffee kurang manis satu", {"intent": "order"},
                [line("bistro", "bru coffee", 1, ["kurang manis"])])
    assert "Dah ada dalam pesanan" in r["text"]
