"""Jakel, 20 Dec 2026: a voice order waited 3 hours because no cashier screen was open at that shop, and its
orders do not go to Telegram. When a shop's screen is not watching, the main cashier / owner chat is told at once."""
import time
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

import kds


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
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req:
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app, raise_server_exceptions=True) as c:
            yield c


ITEM = [{"name": "Milo Ais", "qty": 1, "price": 4.5, "modifiers": []}]


def _send(client, branch, monkeypatch):
    import main
    monkeypatch.setattr(main, "CASHIER_CHAT_ID", "cashier-chat")
    monkeypatch.setattr(main, "OWNER_CHAT_ID", "cashier-chat")
    monkeypatch.delenv(f"TELEGRAM_CHAT_{branch.upper()}", raising=False)
    with patch("main.send_message") as sent:
        r = client.post("/api/voice/order", json={"table_number": "T16", "branch": branch, "items": ITEM})
    assert r.status_code == 200 and r.json()["status"] == "sent", r.text
    return [c.args for c in sent.call_args_list]


def test_no_screen_at_the_shop_tells_the_main_chat(client, monkeypatch):
    monkeypatch.setattr(kds, "_STARTED", time.time() - 3600)
    kds._LAST_LOOK.pop("jakel", None)
    calls = _send(client, "jakel", monkeypatch)
    assert len(calls) == 1
    chat, text = calls[0][0], calls[0][1]
    assert chat == "cashier-chat" and "TIADA SKRIN CASHIER" in text and "Milo Ais" in text


def test_a_screen_open_at_the_shop_needs_no_warning(client, monkeypatch):
    monkeypatch.setattr(kds, "_STARTED", time.time() - 3600)
    r = client.get("/api/kds/orders", params={"view": "active", "branch": "jakel"})
    assert r.status_code == 200
    assert _send(client, "jakel", monkeypatch) == []


def test_a_screen_closed_a_while_ago_counts_as_no_screen(client, monkeypatch):
    monkeypatch.setattr(kds, "_STARTED", time.time() - 3600)
    kds._LAST_LOOK["jakel"] = time.time() - 600
    assert len(_send(client, "jakel", monkeypatch)) == 1


def test_right_after_a_restart_no_false_alarm(client, monkeypatch):
    monkeypatch.setattr(kds, "_STARTED", time.time())
    kds._LAST_LOOK.pop("jakel", None)
    assert _send(client, "jakel", monkeypatch) == []


@pytest.mark.parametrize("said", ["itu jah", "tu je", "itu jer", "itu sahaja"])
def test_itu_jah_is_that_is_all(said):
    import branches
    w = branches.engine("vista").waiter
    assert w.yes_no(said) == "done"
