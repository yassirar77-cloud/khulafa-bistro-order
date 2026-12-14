# tests/test_many_tables.py
"""Many tables ordering at the same moment: nothing lost, nothing doubled, nothing half-written."""
import threading
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import patch, MagicMock

import pytest
from fastapi.testclient import TestClient

ITEMS = [{"name": "Roti Canai", "qty": 2, "price": 1.5, "modifiers": ["garing"]},
         {"name": "Teh Tarik", "qty": 1, "price": 2.5, "modifiers": []},
         {"name": "Nasi Lemak", "qty": 1, "price": 3.0, "modifiers": ["sambal asing"]}]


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


def _active(client):
    return client.get("/api/kds/orders?view=active&limit=300").json()["orders"]


def test_forty_tables_order_at_once(client):
    before = {o["id"] for o in _active(client)}

    def send(n):
        r = client.post("/api/voice/order", json={"table_number": f"T{n:02d}", "items": ITEMS,
                                                  "client_key": f"many-{n}", "order_note": "semua bungkus"})
        return r.status_code, r.json()

    with ThreadPoolExecutor(20) as pool:
        replies = list(pool.map(send, range(1, 41)))
    assert all(code == 200 and body["status"] == "sent" for code, body in replies)
    assert len({body["order_id"] for _, body in replies}) == 40
    assert len({body["order_number"] for _, body in replies}) == 40
    new = [o for o in _active(client) if o["id"] not in before]
    assert len(new) == 40
    assert all(len(o["items"]) == 3 for o in new)
    assert {o["table_number"] for o in new} == {f"T{n:02d}" for n in range(1, 41)}


def test_double_tap_at_the_same_moment_is_one_order(client):
    before = len(_active(client))
    body = {"table_number": "T07", "items": ITEMS, "client_key": "tap-tap-tap"}
    with ThreadPoolExecutor(6) as pool:
        replies = [f.result().json() for f in [pool.submit(client.post, "/api/voice/order", json=body) for _ in range(6)]]
    assert len({r["order_id"] for r in replies}) == 1
    assert sum(1 for r in replies if not r.get("duplicate")) == 1
    assert len(_active(client)) == before + 1
    import main
    assert "tap-tap-tap" not in main._ORDER_LOCKS


def test_same_order_number_drawn_twice_still_saves_both(client):
    numbers = iter(["KBSAME0001", "KBSAME0001", "KBSAME0002"])
    with patch("main.new_order_number", side_effect=lambda: next(numbers)):
        a = client.post("/api/voice/order", json={"table_number": "T01", "items": ITEMS}).json()
        b = client.post("/api/voice/order", json={"table_number": "T02", "items": ITEMS}).json()
    assert (a["order_number"], b["order_number"]) == ("KBSAME0001", "KBSAME0002")


def test_a_failed_save_leaves_nothing_behind(client):
    import db
    import main
    before = len(_active(client))
    real = main.get_db

    class Breaks:
        def __init__(self, conn):
            self._c, self._n = conn, 0

        def cursor(self):
            outer, cur = self, self._c.cursor()

            class Cur:
                lastrowid = None

                def execute(self, sql, params=None):
                    if "order_items" in sql:
                        outer._n += 1
                        if outer._n == 2:
                            raise RuntimeError("connection dropped")
                    out = cur.execute(sql, params) if params is not None else cur.execute(sql)
                    self.lastrowid = cur.lastrowid
                    return out

                def fetchone(self):
                    return cur.fetchone()
            return Cur()

        def commit(self):
            self._c.commit()

        def rollback(self):
            self._c.rollback()

        def close(self):
            self._c.close()

    with patch("main.get_db", side_effect=lambda: Breaks(real())):
        with pytest.raises(RuntimeError):
            main._save_voice_order("T09", main._clean_items(ITEMS), "")
    assert len(_active(client)) == before      # no order with only one of its three items


def test_odd_input_never_breaks_the_server(client):
    r = client.post("/api/voice/order", json={"table_number": "T03", "items": [
        {"qty": 2}, "teh", None, {"name": "Teh Tarik", "qty": "dua", "modifiers": "kurang manis"},
        {"name": "Roti Canai", "qty": 500, "price": "x"}]})
    assert r.status_code == 200 and r.json()["status"] == "sent"
    order = [o for o in _active(client) if o["id"] == r.json()["order_id"]][0]
    assert [(i["name"], i["qty"], i["note"]) for i in order["items"]] == [("Teh Tarik", 1, "kurang manis"), ("Roti Canai", 99, None)]
    assert client.post("/api/voice/order", json=["x"]).json()["status"] == "error"
    assert client.post("/api/voice/order", json={"items": "teh"}).json()["status"] == "error"
    assert client.post("/api/voice/chat", json=["x"]).status_code == 200


def test_ai_down_asks_to_repeat_and_keeps_the_order(client):
    order = [{"name": "Teh Tarik", "qty": 1, "price": 2.5, "modifiers": []}]
    with patch("brain.understand", return_value=None), patch("main._voice_chat_pipeline") as old:
        r = client.post("/api/voice/chat", json={"message": "roti canai satu", "order": order, "state": {}, "table_number": "T04"})
    assert r.status_code == 200
    assert not old.called                       # the slow older path is not started
    assert r.json()["text"]
    assert [i["name"] for i in r.json()["order"]] == ["Teh Tarik"]


def test_slow_ai_at_one_table_does_not_hold_up_another(client):
    import time
    gate = threading.Event()

    def slow(*a, **k):
        gate.wait(5)
        return None

    with patch("brain.understand", side_effect=slow):
        with ThreadPoolExecutor(1) as pool:
            waiting = pool.submit(client.post, "/api/voice/chat",
                                  json={"message": "roti canai satu", "order": [], "state": {}, "table_number": "T05"})
            time.sleep(0.2)
            started = time.monotonic()
            r = client.post("/api/voice/order", json={"table_number": "T06", "items": ITEMS})
            took = time.monotonic() - started
            gate.set()
            assert waiting.result().status_code == 200
    assert r.json()["status"] == "sent" and took < 2
