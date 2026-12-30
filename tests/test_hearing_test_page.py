"""The private page that compares Chrome's hearing with TinyASR's (/uji-dengar)."""
from fastapi.testclient import TestClient

import main

PAGE = open("static/uji-dengar.html", encoding="utf-8").read()


def test_page_is_served_and_not_indexed():
    r = TestClient(main.app).get("/uji-dengar")
    assert r.status_code == 200 and "Uji Dengar" in r.text
    assert "noindex" in r.headers["x-robots-tag"]


def test_page_can_never_send_an_order_or_talk_to_aisha():
    assert "/api/voice/order-logs" in PAGE                      # the PIN check
    assert PAGE.count("/api/") == 1


def test_page_is_linked_from_nowhere():
    for f in ("staff", "manager", "index", "voice", "cashier"):
        assert "uji-dengar" not in open(f"static/{f}.html", encoding="utf-8").read()
