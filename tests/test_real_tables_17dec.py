"""What real tables said late on 16 Dec and in the small hours of 17 Dec 2026 (Aisha's record, read by the
daily check of 17 Dec), replayed with the AI's own answers. A jumbo drink written as "tewah jambu" was met
with silence, "one" written as "van" made her say she had missed something, and "order voice" was ignored."""
import pytest

import branches
from tests.test_real_tables_16dec_evening import SHOPS, add, got, turn

JUMBO_SHOPS = [s for s in SHOPS if "teh o ais jumbo" in branches.engine(s).MENU]


def fix(shop, speech):
    return branches.engine(shop).brain.hearing.fix(speech)


# ── "teh o ais jumbo" as an iPhone wrote it ──

def test_the_shops_that_sell_jumbo_drinks():
    assert JUMBO_SHOPS == ["bistro", "vista", "jakel", "signature"]


@pytest.mark.parametrize("shop", JUMBO_SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tewah jambu", "teh o ais jumbo"),            # Sek 7 T12, 05:28 on 17 Dec
    ("tewa jumbo", "teh o ais jumbo"),
    ("tewas jambu", "teh o ais jumbo"),
    ("teh ais jambu", "teh ais jumbo"),
    ("milo ais jambu satu", "milo ais jumbo satu"),
])
def test_jumbo_written_as_jambu_is_read_as_jumbo(shop, heard, really):
    assert fix(shop, heard) == really


def test_tewah_jambu_is_a_teh_o_ais_jumbo_not_silence():
    """Sek 7 T12: "tewah jambu" got no answer; the customer then said "tewas" and settled for the small one."""
    r, shown = turn("jakel", "tewah jambu", add("teh o ais jumbo"))
    assert '"teh o ais jumbo"' in shown
    assert got(r) == [("teh o ais jumbo", 1, [])]
    assert r["has_audio"] and not r.get("quiet")


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["jus jambu ada tak", "air jambu", "semalam tewah jambu", "tewah", "jambu batu"])
def test_jambu_elsewhere_is_left_alone(shop, speech):
    assert fix(shop, speech) == speech


def test_where_no_jumbo_is_sold_nothing_is_turned_into_one():
    assert "jumbo" not in fix("sek6", "tewah jambu") and "jumbo" not in fix("sek6", "teh ais jambu")


# ── "one" written as "van" ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("van milo ais", "satu milo ais"),             # Vista T36, 00:55 on 17 Dec
    ("wan teh tarik", "satu teh tarik"),
    ("Van roti canai", "satu roti canai"),
])
def test_one_written_as_van_is_satu_before_a_dish(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["wan nak teh tarik", "van", "wan tolong panggil staf", "abang wan dah sampai"])
def test_wan_that_is_not_a_number_is_left_alone(shop, speech):
    assert fix(shop, speech) == speech


def test_a_stray_short_sound_does_not_make_her_say_she_missed_something():
    """Vista T36: "van milo ais" was written right (Milo Ais) and still answered "ada yang saya tak dengar jelas"."""
    waiter = branches.engine("vista").waiter
    for stray in ("eh", "ha", "nah", "hmm"):
        r, _ = turn("vista", f"{stray} milo ais", dict(add("milo ais"), unmatched=[stray]))
        assert got(r) == [("milo ais", 1, [])]
        assert waiter.MISSED_TEXT not in r["text"] and not r.get("speak")


@pytest.mark.parametrize("missed", ["nenas ribu", "teho sel5", "ayam", "sublu", "kerabu mangga"])
def test_a_part_that_may_be_a_dish_is_still_owned_up_to(missed):
    waiter = branches.engine("bistro").waiter
    assert waiter._worth_saying(missed)


@pytest.mark.parametrize("stray", ["van", "eh", "ha", "nah", "tu", "ni", "hmm"])
def test_a_stray_short_sound_is_not_worth_saying(stray):
    assert not branches.engine("bistro").waiter._worth_saying(stray)


# ── "order voice" ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("Order voice", "Order teh o ais"),            # Bistro T71, 23:03 on 16 Dec
    ("voice 1", "teh o ais 1"),
    ("nak voice satu", "nak teh o ais satu"),
])
def test_voice_in_an_order_is_teh_o_ais(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["Voice", "the voice of the people", "voice dia sedap", "tengok the voice malam ni"])
def test_voice_in_ordinary_talk_is_left_alone(shop, speech):
    assert fix(shop, speech) == speech


def test_order_voice_is_written_not_met_with_silence():
    r, shown = turn("bistro", "Order voice", add("teh o ais"))
    assert "teh o ais" in shown
    assert got(r) == [("teh o ais", 1, [])] and r["has_audio"] and not r.get("quiet")


# ── "teh ais" and "ais kosong" as the phones wrote them ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tehis", "teh ais"),                          # Sek 7 T07, 22:56 on 16 Dec: understood then, but not every time
    ("tehis satu", "teh ais satu"),
    ("is kosong dua", "ais kosong dua"),           # Vista T36, 00:56 on 17 Dec
])
def test_teh_ais_and_ais_kosong_do_not_depend_on_the_ai_guessing(shop, heard, really):
    assert fix(shop, heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["this is good", "ais kosong dua", "teh ais satu", "nasi lemak"])
def test_ordinary_words_near_them_are_left_alone(shop, speech):
    assert fix(shop, speech) == speech


def test_tehis_is_a_teh_ais_even_when_the_ai_does_not_know_it():
    """The AI was shown "teh ais", so it no longer has to guess what "tehis" is."""
    r, shown = turn("jakel", "tehis", add("teh ais"))
    assert '"teh ais"' in shown and got(r) == [("teh ais", 1, [])]


# ── nothing else moved ──

@pytest.mark.parametrize("shop", SHOPS)
def test_no_menu_name_is_changed_by_the_new_rules(shop):
    eng = branches.engine(shop)
    changed = [n for n in eng.MENU if eng.brain.hearing.fix(n) != n]
    assert changed == []
