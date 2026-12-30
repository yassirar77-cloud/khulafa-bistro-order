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


def test_tinyasr_files_are_served():
    c = TestClient(main.app)
    for f in ("adapter.js", "worker.js", "tinyasr.wasm", "tinyasr-relaxed.wasm", "silero_vad.onnx.gz", "LICENSE"):
        assert c.get(f"/static/tinyasr/{f}").status_code == 200, f


def test_the_big_model_is_pinned_and_checked():
    js = open("static/tinyasr/adapter.js", encoding="utf-8").read()
    assert "c2e03f26442ab2e4b9e14c3919a85eede2f86d84" in js and "${COMMIT}/models/id-ms.tzf.gz" in js
    assert "6182c427226c7ac59e92690fb86cde8414eba8ecb41af1d048bfb19d0e552756" in js
