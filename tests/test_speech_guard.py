# tests/test_speech_guard.py
"""Aisha never says, shows or writes down a rude word or anything that is not halal."""
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

import speech_guard as g


def test_no_menu_name_and_none_of_aishas_own_lines_is_ever_blocked():
    import waiter
    from order_engine import MENU
    assert [k for k in MENU if g.bad(k) or g.bad(MENU[k].get("pos_name") or "")] == []
    assert [c for c in waiter.CLIPS if g.bad(waiter._txt(c))] == []


@pytest.mark.parametrize("word,k", [
    ("babi", "not_halal"), ("B4B1", "not_halal"), ("babinya", "not_halal"), ("bacon", "not_halal"),
    ("beer", "not_halal"), ("arak", "not_halal"), ("wine", "not_halal"), ("char siew", "not_halal"),
    ("bodohlah", "rude"), ("pukimak", "rude"), ("f*ck", "rude"), ("fuuuuck", "rude"), ("fking", "rude"),
    ("sh1t", "rude"), ("lancau", "rude"), ("cibai", "rude"),
])
def test_bad_words_are_caught(word, k):
    assert g.kind(f"saya nak {word} satu") == k


@pytest.mark.parametrize("ok", ["rumah", "hamper", "nasi hitam", "kambing", "daging", "roti bom", "kuah kari",
                                "teh o ais limau", "shiitake", "kopi o panas", "sambal sikit", "tosai rumah a"])
def test_ordinary_words_are_left_alone(ok):
    assert g.kind(ok) is None


def test_sentence_is_replaced_and_the_rest_kept():
    out = g.clean_text("Okay. Roti Canai: tambah bacon. Nak apa lagi?")
    assert "bacon" not in out and out.startswith("Okay.") and out.endswith("Nak apa lagi?")
    assert "halal" in out


def test_reply_order_and_notes_are_cleaned():
    r = g.clean_reply({"text": "Maaf, babi tak ada dalam menu kami.", "speak": "Maaf, babi tak ada dalam menu kami.",
                       "order": [{"name": "Roti Canai", "qty": 1, "modifiers": ["garing", "tambah bacon", "bodoh"]}],
                       "order_note": "semua bodoh", "tts_names": ["Teh Ais", "beer"]})
    assert "babi" not in r["text"] and "babi" not in r["speak"]
    assert r["order"][0]["modifiers"] == ["garing"]
    assert r["order_note"] is None and r["tts_names"] == ["Teh Ais"]


@pytest.fixture(scope="module")
def client():
    import init_db
    init_db.init_database()
    import migrate_database
    try:
        migrate_database.migrate_database()
    except Exception:
        pass
    import migrate_add_tables
    migrate_add_tables.migrate()
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req, patch("main.send_message"):
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app, raise_server_exceptions=True) as c:
            yield c


@pytest.mark.parametrize("answer", [
    {"intent": "order", "ops": [{"op": "add", "item": "teh tarik", "qty": 1, "notes": ["tambah arak"]}], "unmatched": ["babi panggang"]},
    {"intent": "question", "ops": [], "unmatched": [], "answer": "Tak ada beer, bodoh."},
    {"intent": "order", "ops": [], "unmatched": ["pukimak"], "order_note": "cepat sikit sial"},
])
def test_chat_reply_never_carries_a_bad_word(client, answer):
    with patch("brain.understand", return_value=answer):
        r = client.post("/api/voice/chat", json={"message": "x", "order": [], "state": {}, "table_number": "T01"}).json()
    import json
    assert not g.bad(json.dumps(r, ensure_ascii=False).replace('"', " ")), r


def test_saved_order_has_no_bad_notes(client):
    r = client.post("/api/voice/order", json={"table_number": "T02", "order_note": "cepat bodoh", "items": [
        {"name": "Teh Tarik", "qty": 1, "price": 2.5, "modifiers": ["kurang manis", "tambah arak"]}]}).json()
    o = [x for x in client.get("/api/kds/orders?view=active&limit=300").json()["orders"] if x["id"] == r["order_id"]][0]
    assert o["items"][0]["note"] == "kurang manis" and not o["note"]


def test_upsell_voice_refuses_bad_text(client):
    assert client.post("/api/upsell/tts", json={"text": "nak beer?"}).status_code == 400
