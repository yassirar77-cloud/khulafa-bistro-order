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
    assert "if (IOS) recognition.abort(); else recognition.stop();" in PAGE
    assert "e.error === 'service-not-allowed'" in PAGE and 'id="typeRow"' in PAGE and "buka halaman ini dalam Safari" in PAGE
