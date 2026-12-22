"""Noise at the table, words the phone runs together, and the permanent record of what customers say.

A mamak shop is loud: the phone writes down other tables, the TV and plates as if they were words
("sublu devil", "kereta hari"). Aisha must not answer noise, must not call noise "not on the menu",
and the phone must stop listening by itself when there is nothing but noise."""
import json
import os
from datetime import datetime
from unittest.mock import MagicMock, patch

import pytest

import branches
import db
import record
from tests.test_real_tables_16dec import got, hear, line, turn

SHOPS = ["bistro", "vista", "sek6", "jakel", "signature"]
NOISE = ["sublu devil", "kereta hari", "di wis", "meja sublu saya tengok", "dia kata esok", "jom balik",
         "apa khabar", "hello hello", "siapa tu", "terima kasih banyak", "hari ini hujan"]


# ── words the phone runs together ──

@pytest.mark.parametrize("heard,really", [
    ("theopanas", "teh o panas"), ("tehopanas", "teh o panas"), ("tehais", "teh ais"), ("tehoais", "teh o ais"),
    ("tehtarik", "teh tarik"), ("rotitelur", "roti telur"), ("roticanai", "roti canai"), ("milopanas", "milo panas"),
    ("miloais", "milo ais"), ("kopio", "kopi o"), ("limauais", "limau ais"),
])
@pytest.mark.parametrize("shop", SHOPS)
def test_words_run_together_are_taken_apart(shop, heard, really):
    h = branches.engine(shop).brain.hearing
    if really in branches.engine(shop).MENU or " ".join(really.split()[:-1]) in branches.engine(shop).MENU:
        assert h.fix(f"saya nak {heard} satu") == f"saya nak {really} satu"


@pytest.mark.parametrize("shop", SHOPS)
def test_ordinary_words_are_never_taken_apart(shop):
    h = branches.engine(shop).brain.hearing
    for s in ["terima kasih, sekarang nak bayar", "selamat petang kakak, boleh tolong hantar cepat sikit",
              "kurang manis, tambah pedas, bungkus semua sekali", "tandas kat mana, ada wifi tak",
              "saya nak roti canai dua dengan teh tarik kurang manis", "pisang goreng tiga, cendol satu"]:
        assert h.fix(s) == s


# ── which reading of a sentence to trust ──

def test_a_reading_with_menu_words_wins_over_one_with_noise():
    h = branches.engine("vista").brain.hearing
    best, rest = h.best_hearing("manggis gurun ayam", [{"text": "manggis gurun ayam", "confidence": 0.7},
                                                       {"text": "maggi goreng ayam", "confidence": 0.3}])
    assert best == "maggi goreng ayam" and "manggis gurun ayam" in rest     # the first reading is kept, not lost
    best, _ = h.best_hearing("sublu devil nasi goreng ayam teh o panas", ["saya nak order nasi goreng ayam teh o panas"])
    assert best == "saya nak order nasi goreng ayam teh o panas"


@pytest.mark.parametrize("top,other", [
    ("teh ais", "teh o ais"),                      # both make sense: the phone's first reading stays
    ("teh o ais", "teh ais"),
    ("nasi lemak rendang", "nasi lemak"),          # the other reading loses a word the customer said
    ("roti canai dua", "roti canai"),
    ("kereta hari", "sublu devil"),                # neither names a menu item
    ("saya nak roti canai kuah banjir", "saya nak roti canai"),
])
def test_the_first_reading_stays_when_another_is_not_clearly_better(top, other):
    h = branches.engine("bistro").brain.hearing
    assert h.best_hearing(top, [top, other])[0] == top


def test_the_better_reading_is_what_the_ai_is_shown():
    eng, out, client = hear("vista", "minggu ring ayam", {"ops": [{"op": "add", "item": "maggi goreng ayam", "qty": 1, "notes": []}]})
    assert out["_read_as"] == "maggi goreng ayam"                             # a known mishearing, put right
    out = eng.brain.understand("manggis gurun ayam satu", [{"text": "manggis gurun ayam satu"}, {"text": "maggi goreng ayam satu"}],
                               [], None, [("test", client, "m")])
    shown = type(client).said_to_ai[-1]
    assert 'CUSTOMER SAID: "maggi goreng ayam satu"' in shown and '"manggis gurun ayam satu"' in shown
    assert out["_read_as"] == "maggi goreng ayam satu"


# ── noise is not "not on the menu" ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("noise", ["sublu devil", "kereta hari", "di wis", "meja sublu"])
def test_noise_is_never_called_not_on_the_menu(shop, noise):
    order = [line(shop, "roti canai")]
    r = turn(shop, f"{noise} roti canai satu lagi", {"ops": [{"op": "add", "item": "roti canai", "qty": 1, "notes": []}],
                                                    "unmatched": [noise]}, order)
    assert "tak ada dalam menu" not in r["text"] and "tak ada dalam menu" not in (r.get("speak") or "")
    assert got(r) == [("roti canai", 2, [])]


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("said,missing", [
    ("saya nak burger satu", "burger"), ("ada pizza tak", "pizza"), ("nasi kerabu satu", "nasi kerabu"),
    ("bagi apam balik dua", "apam balik"), ("saya nak laksa johor", "laksa johor"), ("order sushi", "sushi"),
])
def test_a_real_food_we_do_not_sell_is_still_answered(shop, said, missing):
    r = turn(shop, said, {"ops": [], "unmatched": [missing]})
    assert f"{missing} tak ada dalam menu" in r["text"]


def test_noise_words_are_kept_for_the_record():
    _, out, _ = hear("jakel", "sublu devil nasi goreng ayam", {"ops": [], "unmatched": ["sublu devil"], "intent": "unclear"})
    assert out["unmatched"] == [] and out["noise"] == ["sublu devil"]


# ── Aisha does not answer noise ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("noise", NOISE)
def test_aisha_stays_quiet_on_noise(shop, noise):
    order = [line(shop, "roti canai")]
    r = turn(shop, noise, {"ops": [], "intent": "unclear"}, order)
    assert r["quiet"] and r["noise"] and not r["audio_matches"] and not r.get("speak")
    assert got(r) == [("roti canai", 1, [])]                     # nothing is written, nothing is lost


@pytest.mark.parametrize("said", ["saya nak yang tu", "bagi satu lagi", "nasi apa tu", "roti", "tambah dua", "bil"])
def test_aisha_still_asks_again_when_the_customer_was_ordering(said):
    r = turn("bistro", said, {"ops": [], "intent": "unclear"})
    assert r["audio_matches"] and not r.get("noise")             # "Boleh ulang?" is said out loud


def test_aisha_still_asks_again_when_she_was_waiting_for_an_answer():
    for state in ({"awaiting": "confirm"}, {"awaiting": "drink"}, {"fixing": True},
                  {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}}):
        r = turn("jakel", "sublu devil", {"ops": [], "intent": "unclear"}, [line("jakel", "teh ais")], dict(state))
        assert not r.get("noise") and r["audio_matches"], state
        for k, v in state.items():
            assert r["state"].get(k) == v                        # her question is still waiting


def test_talk_between_people_is_marked_as_noise_for_the_phone():
    r = turn("bistro", "eh kau nak pergi mana lepas ni", {"ops": [], "intent": "other"})
    assert r["quiet"] and r["noise"] and not r["audio_matches"]


def test_a_real_order_is_never_marked_as_noise():
    r = turn("bistro", "roti canai satu", {"ops": [{"op": "add", "item": "roti canai", "qty": 1, "notes": []}]})
    assert not r.get("noise") and r["audio_matches"]


# ── a dish said again: the customer hears the new count at once ──

def test_a_dish_said_again_is_read_back_with_its_new_count():
    order = [line("jakel", "nasi goreng ayam mamak")]
    r = turn("jakel", "nasi goreng ayam mamak teh o panas", {"ops": [
        {"op": "add", "item": "nasi goreng ayam mamak", "qty": 1, "notes": []},
        {"op": "add", "item": "teh o", "qty": 1, "notes": ["panas"]}]}, order)
    assert "Nasi Goreng Ayam Mamak, jadi 2." in r["text"]
    assert any("num_2" in m["audio_path"] for m in r["audio_matches"])        # and she says "dua"
    assert "Teh O (panas)." in r["text"] and "Teh O (panas), jadi" not in r["text"]


def test_a_first_order_is_read_back_as_before():
    r = turn("bistro", "roti canai dua", {"ops": [{"op": "add", "item": "roti canai", "qty": 2, "notes": []}]})
    assert "Roti Canai 2." in r["text"] and "jadi" not in r["text"]


# ── the phone stops listening by itself in a noisy shop ──

def test_the_customer_page_waits_for_a_tap_after_three_noise_turns():
    html = open("static/voice.html").read()
    assert "const NOISE_LIMIT = 3;" in html and "function noteNoise(data)" in html
    assert "if (noteNoise(data)) {" in html
    assert "if (pendingTranscript && !pendingTranscript.confirmed) pendingTranscript = null;" in html   # a Confirm tap is kept
    assert "Bising di sini. Tekan butang mikrofon" in html
    assert "if (!data.noise || noiseStreak === 0) addAiMsg(reply);" in html   # the hint is not repeated after every noise


# ── the permanent record ──

@pytest.fixture()
def client(monkeypatch):
    monkeypatch.setenv("KDS_PIN", "4321")
    monkeypatch.delenv("KDS_MASTER_PIN", raising=False)
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req:
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from fastapi.testclient import TestClient
        from main import app
        with TestClient(app) as c:
            conn = db.connect()
            conn.execute("DELETE FROM aisha_turns")
            conn.commit()
            conn.close()
            yield c


def test_kind_of_a_turn():
    k = record.kind_of
    assert k({"ops": [], "intent": "unclear"}, {"noise": True}) == "noise"
    assert k({"ops": [{"op": "add"}], "intent": "order"}, {}) == "order"
    assert k({"ops": [], "unmatched": ["burger"], "intent": "order"}, {}) == "not_on_menu"
    assert k({"ops": [], "intent": "unclear"}, {}) == "unclear"
    assert k({"ops": [], "intent": "unclear", "_no_ai": True}, {}) == "no_ai"
    assert k(None, {"action": "confirm_order"}) == "sent" and k(None, {}) == "answer"
    assert k({"ops": [], "intent": "question"}, {}) == "question"


def test_every_sentence_is_kept_and_only_staff_can_read_it(client):
    said = {"branch": "jakel", "table_number": "T03", "message": "sublu devil", "order": [],
            "alternatives": [{"text": "sublu devil", "confidence": 0.31}, {"text": "subuh dah", "confidence": 0.1}]}
    with patch("brain.understand", return_value=None), \
            patch.object(branches.engine("jakel").brain, "understand", return_value=None):
        r = client.post("/api/voice/chat", json=said).json()
    assert r["noise"] and r["quiet"]
    client.post("/api/voice/chat", json={"branch": "vista", "table_number": "T13", "message": "ya", "order": []})

    assert client.get("/api/voice/order-logs").status_code == 401
    assert client.get("/api/voice/order-logs?branch=all", headers={"X-KDS-PIN": "0000"}).status_code == 401
    everything = client.get("/api/voice/order-logs?branch=all", headers={"X-KDS-PIN": "4321"}).json()
    assert everything["count"] == 2 and everything["summary"] == {"noise": 1, "answer": 1}
    newest, first = everything["logs"]
    assert (first["branch"], first["table"], first["kind"], first["heard"]) == ("jakel", "T03", "noise", "sublu devil")
    assert first["alternatives"] == [{"text": "sublu devil", "confidence": 0.31}, {"text": "subuh dah", "confidence": 0.1}]
    assert first["whisper_transcript"] == "sublu devil"                       # the old name still works
    assert (newest["branch"], newest["kind"]) == ("vista", "answer")

    one_shop = client.get("/api/voice/order-logs?branch=jakel&kind=problems", headers={"X-KDS-PIN": "4321"}).json()
    assert [l["heard"] for l in one_shop["logs"]] == ["sublu devil"]
    today = datetime.now(db.MYT).date().isoformat()
    assert client.get(f"/api/voice/order-logs?branch=vista&day={today}", headers={"X-KDS-PIN": "4321"}).json()["count"] == 1
    assert client.get("/api/voice/order-logs?branch=vista&day=2020-01-01", headers={"X-KDS-PIN": "4321"}).json()["count"] == 0
    assert client.get("/api/voice/order-logs?day=yesterday", headers={"X-KDS-PIN": "4321"}).status_code == 400


def test_a_shop_pin_reads_only_its_own_shop(client, monkeypatch):
    monkeypatch.setenv("KDS_PIN_VISTA", "1111")
    monkeypatch.setenv("KDS_MASTER_PIN", "9999")
    get = lambda q, pin: client.get(f"/api/voice/order-logs?{q}", headers={"X-KDS-PIN": pin}).status_code
    assert get("branch=vista", "1111") == 200 and get("branch=jakel", "1111") == 401
    assert get("branch=all", "1111") == 401 and get("branch=all", "4321") == 401
    assert get("branch=all", "9999") == 200 and get("branch=vista", "9999") == 200


def test_a_broken_record_never_breaks_an_order(client):
    with patch("record.db.connect", side_effect=RuntimeError("database is away")):
        record._forget()
        r = client.post("/api/voice/chat", json={"branch": "bistro", "table_number": "T01", "message": "ya", "order": []})
        assert r.status_code == 200 and r.json()["text"]
        record.save("bistro", "T01", "x", [], None, {})                       # does not raise
        assert record.recent() == [] and record.counts() == {}
    assert record.init()                                                       # and it comes back by itself


def test_old_rows_are_removed(client):
    conn = db.connect()
    conn.execute("INSERT INTO aisha_turns (created_at, branch, kind, heard) VALUES (?, 'bistro', 'order', 'lama')",
                 (db.utc_now_str(days=-(record.KEEP_DAYS + 1)),))
    conn.execute("INSERT INTO aisha_turns (created_at, branch, kind, heard) VALUES (?, 'bistro', 'order', 'baru')",
                 (db.utc_now_str(days=-1),))
    conn.commit()
    conn.close()
    record._forget()
    assert record.init()
    assert [r["heard"] for r in record.recent(branch="bistro")] == ["baru"]


def test_the_record_page_is_there_and_linked(client):
    r = client.get("/rekod")
    assert r.status_code == 200 and "/api/voice/order-logs" in r.text and "X-KDS-PIN" in r.text
    assert 'href="/rekod"' in open("static/manager.html").read() and 'href="/rekod"' in open("static/staff.html").read()


# ── an order is never sent on noise ──

@pytest.mark.parametrize("noise", ["sublu devil", "kereta hari", "meja sublu saya tengok", "nasi goreng ayam", "apa tu"])
def test_noise_while_aisha_waits_for_betul_never_sends_the_order(noise):
    """Aisha read the order back and waits for "betul". The phone hears noise and the AI reads a yes into it."""
    order = [line("bistro", "teh tarik")]
    r = turn("bistro", noise, {"ops": [], "answer_to_aisha": "yes", "intent": "order"}, order, {"awaiting": "confirm"})
    assert r["action"] != "confirm_order" and got(r) == [("teh tarik", 1, [])]
    assert r["state"].get("awaiting") == "confirm"               # her question is still waiting


@pytest.mark.parametrize("said", ["ya betul dah", "ok hantar je kak", "betul betul, hantar terus", "dah, tu je", "confirm",
                                  "ya", "okay boleh", "setuju", "yes correct", "dah cukup terima kasih",
                                  "ha'ah betullah tu", "oklah hantarkan"])
def test_a_real_yes_still_sends_the_order(said):
    order = [line("bistro", "teh tarik")]
    r = turn("bistro", said, {"ops": [], "answer_to_aisha": "yes", "intent": "order"}, order, {"awaiting": "confirm"})
    assert r["action"] == "confirm_order"


def test_a_number_after_a_dish_does_not_make_the_noise_after_it_a_food():
    r = turn("jakel", "roti canai satu teh tarik satu kereta hari sublu", {"ops": [
        {"op": "add", "item": "roti canai", "qty": 1, "notes": []}, {"op": "add", "item": "teh tarik", "qty": 1, "notes": []}],
        "unmatched": ["kereta hari sublu"]})
    assert "tak ada dalam menu" not in r["text"] and got(r) == [("roti canai", 1, []), ("teh tarik", 1, [])]


# ── a customer who repeats the order is told it is already written ──

def test_repeating_the_order_gets_dah_ada_not_boleh_ulang():
    order = [line("jakel", "nasi goreng ayam mamak"), line("jakel", "teh o", mods=["panas"])]
    r = turn("jakel", "sublu devil nasi goreng ayam teo panas", {"ops": [], "intent": "unclear", "unmatched": ["sublu devil"]}, order)
    assert r["text"].startswith("Dah ada dalam pesanan: Nasi Goreng Ayam Mamak, Teh O.")
    assert r["audio_matches"] and not r.get("noise") and "unclear_n" not in r["state"]
    assert got(r) == [("nasi goreng ayam mamak", 1, []), ("teh o", 1, ["panas"])]


def test_a_different_dish_with_the_same_first_words_is_not_called_already_ordered():
    eng = branches.engine("bistro")
    order = [line("bistro", "teh o")]
    assert eng.brain.already_ordered("teh o ais satu", order) == []          # teh o ais is another drink
    assert eng.brain.already_ordered("teh o", order) == ["Teh O"]
    assert eng.brain.already_ordered("nasi goreng", [line("bistro", "nasi goreng kampung")]) == []   # too little to tell
    assert eng.brain.already_ordered("kereta hari", order) == []


def test_not_a_yes_to_a_suggestion_is_not_counted_as_noise():
    r = turn("jakel", "saya mahu order boleh", {"ops": [], "answer_to_aisha": "yes", "intent": "order"},
             [line("jakel", "teh ais")], {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}})
    assert got(r) == [("teh ais", 1, [])] and not r.get("noise")
