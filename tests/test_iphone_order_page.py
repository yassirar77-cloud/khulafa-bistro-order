"""The order page on an iPhone (31 Dec): sound, microphone and sentences follow Safari's own rules, and a phone
that cannot listen at all can type its order. The page says what went wrong, so the server log shows it."""
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

import main

PAGE = (Path(__file__).resolve().parent.parent / "static" / "voice.html").read_text(encoding="utf-8")
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 18_2 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) "


@pytest.mark.parametrize("ua,kind", [
    (IPHONE + "Version/18.2 Mobile/15E148 Safari/604.1", "iPhone iOS 18.2 Safari"),
    (IPHONE + "CriOS/131.0 Mobile/15E148 Safari/604.1", "iPhone iOS 18.2 Chrome"),
    (IPHONE + "Mobile/15E148 Instagram 360.0", "iPhone iOS 18.2 Instagram"),
    (IPHONE + "Mobile/15E148", "iPhone iOS 18.2 in-app browser"),
    ("Mozilla/5.0 (Linux; Android 14; SM-A546E) AppleWebKit/537.36 Chrome/131.0 Mobile Safari/537.36", "Android Chrome"),
    ("", "other"),
])
def test_kind_of_phone(ua, kind):
    assert main._phone_kind(ua) == kind


def test_the_page_reports_and_nothing_is_stored(capsys):
    c = TestClient(main.app)
    r = c.post("/api/voice/client-event", json={"what": "sound blocked NotAllowedError\n<script>", "branch": "bistro", "table": "T01"},
               headers={"user-agent": IPHONE + "Version/18.2 Mobile/15E148 Safari/604.1"})
    assert r.status_code == 200
    out = capsys.readouterr().out
    assert "[Phone] iPhone iOS 18.2 Safari | bistro T01 | sound blocked NotAllowedError" in out and "<script>" not in out
    assert c.post("/api/voice/client-event", content=b"not json").status_code == 200


def test_iphone_rules_are_in_the_page():
    assert "voiceEl.play()" in PAGE and "(IOS && voiceEl) ? voiceEl : new Audio(url)" in PAGE     # one element, unlocked in a tap
    assert "iosPriming = true; try { recognition.start(); }" in PAGE                                # microphone asked inside the tap
    assert "iosQuietTimer = setTimeout" in PAGE                                                     # a pause ends the sentence
    assert "if (APPLE_EAR) recognition.abort(); else recognition.stop();" in PAGE
    assert "e.error === 'service-not-allowed'" in PAGE and 'id="typeRow"' in PAGE and "buka halaman ini dalam Safari" in PAGE


# ── the page's own ear: an iPhone's built-in listening goes deaf (an open Apple bug), so the sound goes to the server ──

def wav(seconds=1.0):
    import struct
    n = int(16000 * seconds) * 2
    return b"RIFF" + struct.pack("<I", 36 + n) + b"WAVEfmt " + struct.pack("<IHHIIHH", 16, 1, 1, 16000, 32000, 2, 16) + b"data" + struct.pack("<I", n) + bytes(n)


def test_an_iphone_listens_with_the_pages_own_ear():
    assert "const OWN_EAR = (IOS && EAR_ASKED !== 'apple') || EAR_ASKED === 'own';" in PAGE
    assert "const SR = OWN_EAR ? OwnEar : (window.SpeechRecognition || window.webkitSpeechRecognition);" in PAGE
    assert "mute.gain.value = 0" in PAGE                      # the microphone is never played back
    assert "'/api/voice/hear?branch='" in PAGE


def test_a_sentence_of_sound_comes_back_as_words(monkeypatch, capsys):
    seen = {}

    def hear(audio, branch):
        seen.update(n=len(audio), branch=branch)
        return "teh tarik dua"
    monkeypatch.setattr(main, "_hear", hear)
    monkeypatch.setitem(main._HEARD, "n", 0)
    c = TestClient(main.app)
    r = c.post("/api/voice/hear?branch=sek6&table=T17", content=wav(), headers={"content-type": "audio/wav"})
    assert r.status_code == 200 and r.json() == {"text": "teh tarik dua"} and seen["branch"] == "sek6"
    assert "[Hear]" in capsys.readouterr().out


def test_what_is_not_a_short_sentence_is_refused(monkeypatch):
    called = []
    monkeypatch.setattr(main, "_hear", lambda a, b: called.append(1) or "x")
    monkeypatch.setitem(main._HEARD, "n", 0)
    c = TestClient(main.app)
    assert c.post("/api/voice/hear", content=b"hello there, not sound at all").status_code == 400
    assert c.post("/api/voice/hear", content=wav(30)).status_code == 400            # far too long
    assert c.post("/api/voice/hear?branch=nosuchshop", content=wav()).status_code == 404
    assert c.post("/api/voice/hear", content=wav(0.1)).json() == {"text": ""}       # nothing said: the AI is not asked
    assert not called


def test_listening_has_a_ceiling_and_fails_politely(monkeypatch):
    monkeypatch.setattr(main, "_hear", lambda a, b: "ok")
    monkeypatch.setitem(main._HEARD, "at", __import__("time").time())
    monkeypatch.setitem(main._HEARD, "n", main.HEAR_PER_MINUTE)
    c = TestClient(main.app)
    assert c.post("/api/voice/hear", content=wav()).status_code == 429
    monkeypatch.setitem(main._HEARD, "n", 0)

    def broken(a, b):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(main, "_hear", broken)
    r = c.post("/api/voice/hear", content=wav())
    assert r.status_code == 502 and "secret" not in r.text


def test_the_table_page_is_never_an_old_copy():
    r = TestClient(main.app).get("/b/bistro/table/T01")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("model_said,words", [
    ("Teh tarik, dua.", "Teh tarik dua"),
    ("muzik", ""), (".", ""), ("", ""),
    ("Pesanan di restoran mamak Malaysia, Bahasa Melayu. roti canai, teh o ais, teh tarik", ""),
    ("Apa nak buat. Apa nak buat. Apa nak buat. Apa nak buat.", "Apa nak buat"),
    ("Order apa Teh o ais Teh o limau ais Teh o ais Teh o limau ais Teh o ais Teh o limau ais", "Order apa Teh o ais Teh o limau ais"),
    ("teh ais satu teh ais dua", "teh ais satu teh ais dua"), ("roti canai dua teh tarik dua", "roti canai dua teh tarik dua"),
    ([{"text": "milo ais"}], "milo ais"),
])
def test_what_the_speech_model_makes_up_is_not_words(model_said, words):        # 1 Jan: dishes written from plain noise
    assert main._heard_words(model_said) == words


def test_the_speech_model_gets_no_list_of_dishes(monkeypatch):
    """Given the menu as a hint, it answered with that list on noise, and Aisha wrote the dishes."""
    sent = {}

    class R:
        def raise_for_status(self): pass
        def json(self): return {"choices": [{"message": {"content": "teh tarik"}}]}
    monkeypatch.setenv("DASHSCOPE_API_KEY", "x"); monkeypatch.setenv("QWEN_API_URL", "https://example.invalid/v1")
    monkeypatch.setattr(main.requests, "post", lambda url, **kw: sent.update(kw["json"]) or R())
    assert main._hear(wav(), "bistro") == "teh tarik"
    assert [m["role"] for m in sent["messages"]] == ["user"] and "roti canai" not in str(sent)
