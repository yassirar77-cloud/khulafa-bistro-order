"""MejaPOS (cloudpos/): the full path of an order, and the things that must never go wrong.

Each test signs up its own restaurant, so tests also prove restaurants are kept apart."""
import base64
from datetime import timedelta
import itertools
import os
import tempfile

import pytest

_DB = os.path.join(tempfile.mkdtemp(prefix="cloudpos-test-"), "t.db")
os.environ["CLOUDPOS_DATABASE_URL"] = "sqlite:///" + _DB
for _k in ("CLOUDPOS_RESEND_API_KEY", "CLOUDPOS_SMTP_HOST", "CLOUDPOS_SIGNUP_CODE"):
    os.environ.pop(_k, None)

from fastapi.testclient import TestClient  # noqa: E402

from cloudpos import mailer, models as m, printing, reports  # noqa: E402
from cloudpos.app import app  # noqa: E402
from cloudpos.database import SessionLocal, init_db  # noqa: E402
from cloudpos.security import limiter  # noqa: E402

init_db()
client = TestClient(app)
_n = itertools.count(1)


class Shop:
    """One signed-up restaurant with a small menu, a kitchen printer, a drinks printer and a paired tablet."""

    def __init__(self, with_printers=True):
        limiter.hits.clear()
        n = next(_n)
        self.email = f"owner{n}@example.com"
        r = client.post("/api/auth/signup", json={"email": self.email, "password": "secret-pass-1", "restaurant": f"Kedai {n}",
                                                  "name": "Owner", "pin": "4821"})
        assert r.status_code == 200, r.text
        self.h = {"Authorization": "Bearer " + r.json()["token"]}
        self.code = r.json()["outlet_code"]
        self.outlet_id = r.json()["outlet_id"]
        st = {s["name"]: s["id"] for s in self.get("/api/admin/stations")}
        self.kitchen, self.drinks = st["Kitchen"], st["Drinks"]
        food = self.post("/api/admin/categories", {"name": "Makanan", "station_id": self.kitchen})["id"]
        minum = self.post("/api/admin/categories", {"name": "Minuman", "station_id": self.drinks})["id"]
        self.nasi = self.post("/api/admin/items", {"name": "Nasi Goreng Ayam", "category_id": food, "price": 950,
                                                   "aliases": "nasi goreng ayam biasa, NGA"})["id"]
        self.roti = self.post("/api/admin/items", {"name": "Roti Canai", "category_id": food, "price": 150})["id"]
        self.teh = self.post("/api/admin/items", {"name": "Teh Tarik", "category_id": minum, "price": 250, "takeaway_price": 300})["id"]
        self.tables = {t["name"]: t for t in self.get("/api/admin/tables")}
        self.methods = {p["name"]: p["id"] for p in self.get("/api/admin/payment-methods")}
        self.device_token = None
        if with_printers:
            self.kp = self.post("/api/admin/printers", {"name": "Kitchen printer", "host": "192.168.1.50"})["id"]
            self.dp = self.post("/api/admin/printers", {"name": "Bar printer", "host": "192.168.1.51", "paper_mm": 58})["id"]
            self.cp = self.post("/api/admin/printers", {"name": "Counter printer", "host": "192.168.1.52"})["id"]
            self.put(f"/api/admin/stations/{self.kitchen}", {"printer_id": self.kp})
            self.put(f"/api/admin/stations/{self.drinks}", {"printer_id": self.dp})
            self.put("/api/admin/settings", {"settings": {"receipt_printer_id": self.cp}})
            code = self.post("/api/devices", {"name": "Counter tablet"})["pair_code"]
            r = client.post("/api/bridge/pair", json={"code": code, "device_name": "SM-T500"})
            assert r.status_code == 200, r.text
            self.device_token = r.json()["device_token"]

    def get(self, url, ok=200):
        r = client.get(url, headers=self.h)
        assert r.status_code == ok, r.text
        return r.json()

    def post(self, url, body=None, ok=200):
        r = client.post(url, json=body or {}, headers=self.h)
        assert r.status_code == ok, r.text
        return r.json()

    def put(self, url, body, ok=200):
        r = client.put(url, json=body, headers=self.h)
        assert r.status_code == ok, r.text
        return r.json()

    def poll(self, results=None):
        r = client.post("/api/bridge/poll", json={"app_version": "1.0", "results": results or []},
                        headers={"Authorization": "Bearer " + self.device_token})
        assert r.status_code == 200, r.text
        return r.json()["jobs"]

    def print_all(self):
        """Tablet takes the waiting jobs and reports them printed. Returns the jobs."""
        jobs = self.poll()
        self.poll([{"job_id": j["job_id"], "ok": True} for j in jobs])
        return jobs

    def table_order(self, table="T1", lines=None, send=True):
        o = self.post("/api/till/orders", {"order_type": "dine_in", "table_id": self.tables[table]["id"]})
        return self.post(f"/api/till/orders/{o['id']}/items", {"lines": lines or [{"item_id": self.nasi, "qty": 2}, {"item_id": self.teh, "qty": 1}],
                                                               "send": send})


def text_of(job):
    return base64.b64decode(job["data_b64"]).decode("cp437")


# ------------------------------------------------------------ kitchen tickets by station

def test_order_prints_one_ticket_per_station_on_the_right_printer():
    s = Shop()
    o = s.table_order(lines=[{"item_id": s.nasi, "qty": 2, "note": "kurang pedas"}, {"item_id": s.roti, "qty": 1}, {"item_id": s.teh, "qty": 3}])
    assert o["unsent"] == 0 and o["kots"] == 2
    jobs = s.poll()
    assert len(jobs) == 2
    by_printer = {j["printer"]["name"]: text_of(j) for j in jobs}
    assert set(by_printer) == {"Kitchen printer", "Bar printer"}
    assert "2 x Nasi Goreng Ayam" in by_printer["Kitchen printer"] and "kurang pedas" in by_printer["Kitchen printer"]
    assert "1 x Roti Canai" in by_printer["Kitchen printer"] and "Teh Tarik" not in by_printer["Kitchen printer"]
    assert "3 x Teh Tarik" in by_printer["Bar printer"] and "Nasi" not in by_printer["Bar printer"]
    assert "T1" in by_printer["Kitchen printer"]
    assert jobs[0]["printer"]["host"].startswith("192.168.1.") and jobs[0]["printer"]["port"] == 9100


def test_items_are_never_sent_to_the_kitchen_twice():
    s = Shop()
    o = s.table_order()
    assert len(s.print_all()) == 2
    s.post(f"/api/till/orders/{o['id']}/send")
    assert s.poll() == []
    o = s.post(f"/api/till/orders/{o['id']}/items", {"lines": [{"item_id": s.roti, "qty": 1}], "send": True})
    jobs = s.poll()
    assert len(jobs) == 1 and "Roti Canai" in text_of(jobs[0]) and "Nasi" not in text_of(jobs[0])


def test_item_station_overrides_category_station():
    s = Shop()
    s.put(f"/api/admin/items/{s.roti}", {"station_id": s.drinks})
    s.table_order(lines=[{"item_id": s.roti, "qty": 1}])
    jobs = s.poll()
    assert [j["printer"]["name"] for j in jobs] == ["Bar printer"]


def test_no_printer_is_reported_not_hidden():
    s = Shop(with_printers=False)
    o = s.table_order()
    assert o["kots"] == 2
    problems = s.get("/api/print-jobs?problems=1")
    assert len(problems) == 2 and all(p["status"] == "no_printer" for p in problems)
    assert s.get("/api/dashboard")["print_problems"] == 2


# ------------------------------------------------------------ the tablet link

def test_job_not_acknowledged_is_given_out_again_and_marked():
    s = Shop()
    s.table_order(lines=[{"item_id": s.nasi, "qty": 1}])
    first = s.poll()
    assert len(first) == 1 and s.poll() == []          # in the tablet's hands: not handed out twice
    with SessionLocal() as db:                           # a minute passes with no answer from the tablet
        from datetime import timedelta
        j = db.get(m.PrintJob, first[0]["job_id"])
        j.sent_at = j.sent_at - timedelta(seconds=60)
        db.commit()
    again = s.poll()
    assert [j["job_id"] for j in again] == [first[0]["job_id"]]
    assert "RESENT" in text_of(again[0]) and "RESENT" not in text_of(first[0])
    s.poll([{"job_id": again[0]["job_id"], "ok": True}])
    assert s.poll() == [] and s.get("/api/print-jobs?problems=1") == []


def test_failed_print_retries_then_shows_as_a_problem(monkeypatch):
    s = Shop()
    s.table_order(lines=[{"item_id": s.nasi, "qty": 1}])
    monkeypatch.setattr(printing, "MAX_ATTEMPTS", 2)
    job = s.poll()[0]
    s.poll([{"job_id": job["job_id"], "ok": False, "error": "Connection refused 192.168.1.50:9100"}])
    with SessionLocal() as db:                           # skip the short wait before the second try
        j = db.get(m.PrintJob, job["job_id"])
        assert j.status == "queued"
        j.sent_at = None
        db.commit()
    job2 = s.poll()[0]
    assert job2["job_id"] == job["job_id"]
    s.poll([{"job_id": job["job_id"], "ok": False, "error": "Connection refused 192.168.1.50:9100"}])
    problems = s.get("/api/print-jobs?problems=1")
    assert len(problems) == 1 and problems[0]["status"] == "failed" and "refused" in problems[0]["error"]
    printers = {p["name"]: p for p in s.get("/api/admin/printers")}
    assert "refused" in printers["Kitchen printer"]["last_error"]
    s.post(f"/api/print-jobs/{job['job_id']}/retry")
    assert s.poll()[0]["job_id"] == job["job_id"]


def test_a_late_repeated_answer_changes_nothing():
    s = Shop()
    s.table_order(lines=[{"item_id": s.nasi, "qty": 1}])
    job = s.poll()[0]
    s.poll([{"job_id": job["job_id"], "ok": True}])
    s.poll([{"job_id": job["job_id"], "ok": False, "error": "late"}])
    assert s.get("/api/print-jobs?problems=1") == []


def test_pairing_code_works_once_and_unpaired_tablet_gets_401():
    s = Shop()
    code = s.post("/api/devices", {"name": "Kitchen tablet"})["pair_code"]
    assert client.post("/api/bridge/pair", json={"code": code}).status_code == 200
    assert client.post("/api/bridge/pair", json={"code": code}).status_code == 404
    assert client.post("/api/bridge/poll", json={}, headers={"Authorization": "Bearer nope"}).status_code == 401
    dev = [d for d in s.get("/api/devices") if d["name"] == "Counter tablet"][0]
    client.delete(f"/api/devices/{dev['id']}", headers=s.h)
    assert client.post("/api/bridge/poll", json={}, headers={"Authorization": "Bearer " + s.device_token}).status_code == 401


def test_new_pairing_code_replaces_the_old_one_on_the_same_waiting_tablet():
    s = Shop()
    first = s.post("/api/devices", {"name": "New tablet"})
    second = s.post("/api/devices", {"name": "New tablet"})
    assert second["id"] == first["id"] and second["valid_minutes"] == 60
    assert len([d for d in s.get("/api/devices") if not d["paired"]]) == 1
    if first["pair_code"] != second["pair_code"]:
        r = client.post("/api/bridge/pair", json={"code": first["pair_code"]})
        assert r.status_code == 404 and "NEW" in r.json()["detail"]
    assert client.post("/api/bridge/pair", json={"code": second["pair_code"]}).status_code == 200


def test_pairing_code_still_works_after_half_an_hour():
    s = Shop()
    r = s.post("/api/devices", {"name": "New tablet"})
    with SessionLocal() as db:
        d = db.get(m.BridgeDevice, r["id"])
        d.pair_expires_at = d.pair_expires_at - timedelta(minutes=30)
        db.commit()
    assert client.post("/api/bridge/pair", json={"code": r["pair_code"]}).status_code == 200


def test_printer_tied_to_one_tablet_is_only_printed_by_that_tablet():
    s = Shop()
    code = s.post("/api/devices", {"name": "Kitchen tablet"})["pair_code"]
    other = client.post("/api/bridge/pair", json={"code": code}).json()
    s.put(f"/api/admin/printers/{s.kp}", {"device_id": other["device_id"]})
    s.table_order(lines=[{"item_id": s.nasi, "qty": 1}])
    assert s.poll() == []
    r = client.post("/api/bridge/poll", json={}, headers={"Authorization": "Bearer " + other["device_token"]})
    assert len(r.json()["jobs"]) == 1


def test_escpos_bytes_fit_the_paper():
    doc = [{"t": "KITCHEN", "a": "c", "b": True, "s": 2}, {"l": "2 x Nasi Goreng Kampung Special Extra Pedas Sekali", "r": "19.00"}, {"hr": "-"}]
    for mm, width in ((80, 48), (58, 32)):
        for line in printing.to_text(doc, width).split("\n"):
            assert len(line) <= width
        raw = printing.to_escpos(doc, mm)
        assert raw.startswith(b"\x1b@") and raw.endswith(b"\x1dV\x42\x00")
    assert not printing.to_escpos(doc, 80, cut=False).endswith(b"\x1dV\x42\x00")


# ------------------------------------------------------------ money

def test_totals_tax_service_discount_and_5_sen_rounding():
    s = Shop()
    tax = s.get("/api/admin/taxes")[0]["id"]
    s.put("/api/admin/settings", {"settings": {"default_tax_id": tax, "service_charge_bp": 1000}})
    o = s.table_order(lines=[{"item_id": s.nasi, "qty": 1}, {"item_id": s.teh, "qty": 1}])     # 9.50 + 2.50 = 12.00
    assert (o["subtotal"], o["service"], o["tax"]) == (1200, 120, 79)                           # 6% of 13.20 = 0.792
    assert o["total"] == 1400 and o["rounding"] == 1                                            # 13.99 -> 14.00
    o = s.post(f"/api/till/orders/{o['id']}/discount", {"kind": "percent", "value": 1000})      # 10 %
    assert (o["discount"], o["service"], o["tax"], o["total"]) == (120, 108, 71, 1260)          # 12.59 -> 12.60


def test_takeaway_price_is_used_for_takeaway():
    s = Shop()
    o = s.post("/api/till/orders", {"order_type": "takeaway"})
    o = s.post(f"/api/till/orders/{o['id']}/items", {"lines": [{"item_id": s.teh, "qty": 2}], "send": True})
    assert o["total"] == 600 and o["label"].startswith("Takeaway")
    assert "TAKEAWAY" in text_of(s.poll()[0])


def test_payment_needs_an_open_shift_and_the_exact_bill():
    s = Shop()
    o = s.table_order(lines=[{"item_id": s.nasi, "qty": 2}])                                    # 19.00
    pay = lambda body, ok=200: s.post(f"/api/till/orders/{o['id']}/pay", body, ok)              # noqa: E731
    assert "shift" in pay({"payments": [{"method_id": s.methods["Cash"], "amount": 2000}]}, 409)["detail"].lower()
    s.post("/api/till/shift/open", {"opening_float": 10000})
    assert "Short by 4.00" in pay({"payments": [{"method_id": s.methods["Cash"], "amount": 1500}]}, 422)["detail"]
    assert pay({"payments": [{"method_id": s.methods["QR Pay"], "amount": 2000}]}, 422)["detail"].startswith("Card / QR")
    paid = pay({"payments": [{"method_id": s.methods["QR Pay"], "amount": 1000}, {"method_id": s.methods["Cash"], "amount": 5000}]})
    assert paid["status"] == "paid" and paid["change"] == 4100
    assert [(p["method"], p["amount"]) for p in paid["payments"]] == [("QR Pay", 1000), ("Cash", 900)]
    assert "already paid" in pay({"payments": [{"method_id": s.methods["Cash"], "amount": 1900}]}, 409)["detail"]
    assert "Change / Baki" in paid["preview"]


def test_one_open_bill_per_table():
    s = Shop()
    a = s.table_order("T2", send=False)
    b = s.post("/api/till/orders", {"order_type": "dine_in", "table_id": s.tables["T2"]["id"]})
    assert a["id"] == b["id"]
    c = s.table_order("T3")
    assert "already has an open bill" in s.post(f"/api/till/orders/{c['id']}/move", {"table_id": s.tables["T2"]["id"]}, 409)["detail"]


# ------------------------------------------------------------ rights

def staff_headers(s, name, role, pin):
    roles = {r["name"]: r["id"] for r in s.get("/api/admin/roles")}
    s.post("/api/people/staff", {"name": name, "pin": pin, "role_id": roles[role]})
    r = client.post("/api/till/login", json={"outlet_code": s.code, "pin": pin})
    assert r.status_code == 200, r.text
    return {"Authorization": "Bearer " + r.json()["token"]}


def test_waiter_cannot_cancel_a_sent_item_but_manager_can_and_kitchen_is_told():
    s = Shop()
    waiter = staff_headers(s, "Ali", "Waiter", "7392")
    o = s.table_order(lines=[{"item_id": s.nasi, "qty": 1}, {"item_id": s.roti, "qty": 2}])
    s.print_all()
    sent = o["items"][1]["id"]
    r = client.post(f"/api/till/orders/{o['id']}/items/{sent}/void", json={"reason": "salah order"}, headers=waiter)
    assert r.status_code == 403 and "manager" in r.json()["detail"].lower()
    assert client.post(f"/api/till/orders/{o['id']}/discount", json={"kind": "amount", "value": 100}, headers=waiter).status_code == 403
    assert client.post("/api/till/shift/open", json={}, headers=waiter).status_code == 403
    assert client.post("/api/admin/items", json={"name": "X", "price": 1}, headers=waiter).status_code == 403
    assert s.post(f"/api/till/orders/{o['id']}/items/{sent}/void", {}, 422)["detail"].startswith("Give a reason")
    after = s.post(f"/api/till/orders/{o['id']}/items/{sent}/void", {"reason": "salah order"})
    assert after["total"] == 950
    jobs = s.poll()
    assert len(jobs) == 1 and "CANCEL" in text_of(jobs[0]) and "2 x Roti Canai" in text_of(jobs[0])
    assert any(a["action"] == "void_item" and a["amount"] == 300 for a in s.get("/api/reports/audit"))


def test_wrong_pin_is_locked_after_eight_tries_and_pins_are_unique():
    s = Shop()
    staff_headers(s, "Siti", "Cashier", "5560")
    assert "already uses this PIN" in s.post("/api/people/staff", {"name": "Abu", "pin": "5560"}, 409)["detail"]
    assert s.post("/api/people/staff", {"name": "Abu", "pin": "1111"}, 422)["detail"].startswith("That PIN is too easy")
    for _ in range(8):
        assert client.post("/api/till/login", json={"outlet_code": s.code, "pin": "0000"}).status_code == 401
    assert client.post("/api/till/login", json={"outlet_code": s.code, "pin": "5560"}).status_code == 429


def test_one_restaurant_cannot_touch_another():
    a, b = Shop(), Shop()
    oa = a.table_order()
    assert client.get(f"/api/till/orders/{oa['id']}", headers=b.h).status_code == 404
    assert client.put(f"/api/admin/items/{a.nasi}", json={"price": 1}, headers=b.h).status_code == 404
    assert client.post("/api/till/orders", json={"order_type": "dine_in", "table_id": a.tables["T1"]["id"]}, headers=b.h).status_code == 422
    ob = client.post("/api/till/orders", json={"order_type": "takeaway"}, headers=b.h).json()
    assert client.post(f"/api/till/orders/{ob['id']}/items", json={"lines": [{"item_id": a.nasi}]}, headers=b.h).status_code == 422
    assert client.put(f"/api/admin/stations/{b.kitchen}", json={"printer_id": a.kp}, headers=b.h).status_code == 422
    assert all(j["printer"]["name"] != "x" for j in b.poll()) and b.poll() == []     # b's tablet never sees a's tickets
    assert len(a.poll()) == 2
    assert client.get("/api/admin/items", headers={"Authorization": "Bearer wrong"}).status_code == 401


# ------------------------------------------------------------ voice / online order API and QR

def test_voice_order_api_books_once_prints_and_refuses_unknown_items():
    s = Shop()
    key = s.post("/api/admin/api-key")["api_key"]
    kh = {"X-Api-Key": key}
    body = {"external_ref": "aisha-T5-0001", "source": "voice", "table": "t5",
            "items": [{"name": "nasi goreng ayam biasa", "qty": 2, "note": "tak nak sayur"}, {"name": "TEH TARIK", "qty": 1}]}
    r = client.post("/api/v1/orders", json=body, headers=kh)
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["label"] == "T5" and first["total"] == 2150 and len(first["kitchen_tickets"]) == 2 and first["no_printer_for"] == []
    again = client.post("/api/v1/orders", json=body, headers=kh).json()
    assert again["duplicate"] is True and again["order_id"] == first["order_id"]
    jobs = s.poll()
    assert len(jobs) == 2 and all("VOICE ORDER" in text_of(j) for j in jobs)
    assert any("tak nak sayur" in text_of(j) for j in jobs)
    bad = {"external_ref": "aisha-T5-0002", "source": "voice", "table": "T5", "items": [{"name": "Teh Tarik", "qty": 1}, {"name": "Nasi Lemak Royale", "qty": 1}]}
    r = client.post("/api/v1/orders", json=bad, headers=kh)
    assert r.status_code == 422 and '"Nasi Lemak Royale" is not on the menu' in r.json()["detail"]
    assert s.poll() == []                                       # nothing from the refused order reached the kitchen
    assert s.get(f"/api/till/orders/{first['order_id']}")["item_count"] == 3
    assert client.post("/api/v1/orders", json={**bad, "table": "T99"}, headers=kh).status_code == 422
    assert client.post("/api/v1/orders", json=body, headers={"X-Api-Key": "mp_wrong"}).status_code == 401
    assert client.post("/api/v1/orders", json={"table": "T5", "items": []}, headers=kh).status_code == 422
    menu = client.get("/api/v1/menu", headers=kh).json()
    assert "NGA" in [x for x in menu["items"] if x["name"] == "Nasi Goreng Ayam"][0]["aliases"] and "T5" in menu["tables"]


def test_second_voice_order_for_a_table_joins_the_open_bill():
    s = Shop()
    kh = {"X-Api-Key": s.post("/api/admin/api-key")["api_key"]}
    a = client.post("/api/v1/orders", json={"external_ref": "r1", "source": "voice", "table": "T4", "items": [{"name": "Roti Canai", "qty": 2}]}, headers=kh).json()
    b = client.post("/api/v1/orders", json={"external_ref": "r2", "source": "voice", "table": "T4", "items": [{"name": "Teh Tarik", "qty": 2}]}, headers=kh).json()
    assert a["order_id"] == b["order_id"] and b["total"] == 800
    assert len(s.print_all()) == 2


def test_qr_order_auto_and_held_for_staff():
    s = Shop()
    token = s.tables["T7"]["qr_token"]
    page = client.get(f"/api/q/{token}").json()
    assert page["table"] == "T7" and len(page["items"]) == 3 and "aliases" not in page["items"][0]
    r = client.post(f"/api/q/{token}/order", json={"client_ref": "c1", "lines": [{"item_id": s.teh, "qty": 2}]})
    assert r.status_code == 200 and r.json()["waiting_for_staff"] is False
    assert client.post(f"/api/q/{token}/order", json={"client_ref": "c1", "lines": [{"item_id": s.teh, "qty": 2}]}).json()["duplicate"]
    assert len(s.print_all()) == 1
    s.put("/api/admin/settings", {"settings": {"qr_auto_accept": False}})
    r = client.post(f"/api/q/{token}/order", json={"client_ref": "c2", "lines": [{"item_id": s.nasi, "qty": 1}]}).json()
    assert r["waiting_for_staff"] is True and s.poll() == []
    o = s.get(f"/api/till/orders/{r['order_id']}")
    assert o["held"] == 1
    s.post("/api/till/shift/open", {})
    assert "waiting to be accepted" in s.post(f"/api/till/orders/{o['id']}/pay", {"payments": [{"method_id": s.methods["Cash"], "amount": 5000}]}, 409)["detail"]
    s.post(f"/api/till/orders/{o['id']}/accept")
    jobs = s.poll()
    assert len(jobs) == 1 and "QR ORDER" in text_of(jobs[0])
    s.put("/api/admin/settings", {"settings": {"qr_ordering": False}})
    assert client.post(f"/api/q/{token}/order", json={"lines": [{"item_id": s.teh}]}).status_code == 403
    assert client.get("/api/q/not-a-token").status_code == 404


def test_sold_out_and_bad_quantity_are_refused():
    s = Shop()
    s.put(f"/api/admin/items/{s.roti}", {"sold_out": True})
    o = s.post("/api/till/orders", {"order_type": "takeaway"})
    assert "sold out" in s.post(f"/api/till/orders/{o['id']}/items", {"lines": [{"item_id": s.roti}]}, 422)["detail"]
    assert s.post(f"/api/till/orders/{o['id']}/items", {"lines": [{"item_id": s.teh, "qty": 0}]}, 422)["detail"].startswith("Quantity")
    assert s.post(f"/api/till/orders/{o['id']}/items", {"lines": [{"item_id": s.teh, "qty": "abc"}]}, 422)


def test_addons_follow_group_rules():
    s = Shop()
    g = s.post("/api/admin/addon-groups", {"name": "Telur", "min_select": 0, "max_select": 1})["id"]
    mata = s.post("/api/admin/addons", {"group_id": g, "name": "Telur Mata", "price": 150})["id"]
    dadar = s.post("/api/admin/addons", {"group_id": g, "name": "Telur Dadar", "price": 200})["id"]
    s.put(f"/api/admin/items/{s.nasi}", {"addon_group_ids": [g]})
    o = s.post("/api/till/orders", {"order_type": "dine_in", "table_id": s.tables["T1"]["id"]})
    add = lambda line, ok=200: s.post(f"/api/till/orders/{o['id']}/items", {"lines": [line], "send": True}, ok)     # noqa: E731
    assert "at most 1" in add({"item_id": s.nasi, "addon_ids": [mata, dadar]}, 422)["detail"]
    assert "not available" in add({"item_id": s.roti, "addon_ids": [mata]}, 422)["detail"]
    done = add({"item_id": s.nasi, "qty": 2, "addon_ids": [mata]})
    assert done["total"] == 2200
    assert "+ Telur Mata" in text_of(s.poll()[0])


# ------------------------------------------------------------ shift close + e-mail

def test_shift_close_report_adds_up_and_is_emailed(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: "smtp")
    monkeypatch.setattr(mailer, "transport", lambda to, subject, text, html, an, at, sender: sent.append((to, subject, text, html, an)))
    monkeypatch.setattr(mailer, "deliver_in_background", lambda *a, **k: mailer.deliver(*a, **k))
    s = Shop()
    s.post("/api/admin/report-emails", {"email": "boss@example.com", "day_close": False})
    s.post("/api/till/shift/open", {"opening_float": 30000})
    a = s.table_order("T1", [{"item_id": s.nasi, "qty": 2}, {"item_id": s.teh, "qty": 2}])                  # 24.00
    s.post(f"/api/till/orders/{a['id']}/pay", {"payments": [{"method_id": s.methods["Cash"], "amount": 5000}]})
    b = s.table_order("T2", [{"item_id": s.roti, "qty": 4}])                                                # 6.00
    s.post(f"/api/till/orders/{b['id']}/pay", {"payments": [{"method_id": s.methods["QR Pay"], "amount": 600}]})
    s.table_order("T3", [{"item_id": s.teh, "qty": 1}])                                                     # left open: 2.50
    s.post("/api/till/shift/cash", {"kind": "out", "amount": 2000, "reason": "Beli ais"})
    assert s.post("/api/till/shift/close", {}, 422)["detail"].startswith("Count the cash")
    out = s.post("/api/till/shift/close", {"denominations": {"10000": 3, "1000": 0, "100": 4, "coins": 50}, "closing_float": 30000})
    sm = out["summary"]
    assert (sm["bills"], sm["total"], sm["cash_sales"], sm["non_cash_sales"]) == (2, 3000, 2400, 600)
    assert sm["expected_cash"] == 30000 + 2400 - 2000 and sm["counted_cash"] == 30450 and sm["difference"] == 50
    assert (sm["pending_bills"], sm["pending_amount"]) == (1, 250)
    assert {r["name"]: r["amount"] for r in sm["categories"]} == {"Makanan": 2500, "Minuman": 500}
    assert {r["name"]: (r["qty"], r["amount"]) for r in sm["items"]}["Roti Canai"] == (4, 600)
    assert sum(r["amount"] for r in sm["methods"]) == sm["total"]
    assert out["email"]["status"] in ("pending", "sent")
    assert len(sent) == 1
    to, subject, text, html, attach = sent[0]
    assert set(to) == {s.email, "boss@example.com"} and "SHIFT CLOSE 1" in subject and attach.endswith(".txt")
    assert "TOTAL SALES" in text and "30.00" in text and "Roti Canai" in text and "Beli ais" in text
    assert "over by MYR 0.50" in html and "1 bill(s) still open" in html
    shifts = s.get("/api/reports/shifts")
    assert shifts[0]["email"]["status"] == "sent" and shifts[0]["total"] == 3000
    # day close: boss@ opted out of the day report
    day = s.post("/api/reports/day-close")
    assert day["summary"]["total"] == 3000 and len(sent) == 2 and sent[1][0] == [s.email] and "DAY CLOSE" in sent[1][1]
    assert s.post("/api/reports/day-close", {}, 409)["detail"].startswith("Nothing to close")
    assert any(j["kind"] == "report" for j in s.poll())


def test_email_not_set_up_is_said_plainly_and_never_blocks_closing(monkeypatch):
    monkeypatch.setattr(mailer, "deliver_in_background", lambda *a, **k: mailer.deliver(*a, **k))
    s = Shop()
    s.post("/api/till/shift/open", {})
    out = s.post("/api/till/shift/close", {"counted_cash": 0})
    assert out["summary"]["total"] == 0
    assert s.get("/api/reports/email-log")[0]["status"] == "not_set_up"
    monkeypatch.setattr(mailer, "configured", lambda: "smtp")
    monkeypatch.setattr(mailer, "transport", lambda *a: (_ for _ in ()).throw(RuntimeError("SMTP down")))
    sid = s.get("/api/reports/shifts")[0]["id"]
    r = s.post(f"/api/reports/shifts/{sid}/email")
    assert r["status"] == "failed" and "SMTP down" in r["error"]


def test_dashboard_and_sales_report():
    s = Shop()
    s.post("/api/till/shift/open", {})
    a = s.table_order("T1", [{"item_id": s.nasi, "qty": 1}])
    s.post(f"/api/till/orders/{a['id']}/pay", {"payments": [{"method_id": s.methods["Cash"], "amount": 950}]})
    s.table_order("T2")
    d = s.get("/api/dashboard")
    assert len(d["open"]) == 1 and d["today"]["total"] == 950 and d["shift"]["number"] == 1 and d["devices_online"] == 1
    rep = s.get("/api/reports/sales")
    assert rep["total"] == 950 and rep["days"][0]["bills"] == 1
    assert s.get("/api/reports/monthly")["total"] == 950
    assert s.get("/api/reports/shifts?running=1")[0]["expected_cash"] == 950
    assert client.get("/api/tables/%d/qr.svg" % s.tables["T1"]["id"], headers=s.h).text.startswith("<?xml")


def test_dashboard_home_figures():
    s = Shop()
    s.post("/api/till/shift/open", {})
    a = s.table_order("T1", [{"item_id": s.nasi, "qty": 2}])
    s.post(f"/api/till/orders/{a['id']}/pay", {"payments": [{"method_id": s.methods["Cash"], "amount": 1900}]})
    assert s.get("/api/dashboard")["setup"] == {"categories": 2, "items": 3, "tables": len(s.tables), "printers": 3, "tablets": 1, "staff": 1}
    t = s.get("/api/dashboard/sales?period=today")
    assert t["total"] == 1900 and t["bills"] == 1 and t["average_bill"] == 1900 and t["prev_total"] == 0 and t["days"] == 1
    assert sum(h["amount"] for h in t["hours"]) == 1900 and sum(h["bills"] for h in t["hours"]) == 1
    assert t["top_items"][0]["name"] == "Nasi Goreng Ayam" and t["methods"][0]["name"] == "Cash"
    assert s.get("/api/dashboard/sales?period=yesterday")["total"] == 0
    week = s.get("/api/dashboard/sales?period=7d")
    assert week["total"] == 1900 and week["days"] == 7 and week["average_day"] == 1900 // 7
    assert s.get("/api/dashboard/sales?period=month")["total"] == 1900
    assert s.get("/api/dashboard/sales?period=last_month")["total"] == 0
    day = t["date_from"]
    assert s.get(f"/api/dashboard/sales?period=custom&date_from={day}&date_to={day}")["total"] == 1900
    assert client.get("/api/dashboard/sales?period=nonsense", headers=s.h).status_code == 422
    other = Shop()
    assert other.get("/api/dashboard/sales?period=today")["total"] == 0


def test_pages_are_served():
    for path in ("/", "/till", "/manual", "/q/abc", "/healthz"):
        assert client.get(path).status_code == 200, path


# ------------------------------------------------------------ Aisha at the table

class _FakeVoice:
    """Stands in for the running voice service: records what MejaPOS passes on to it."""

    def __init__(self):
        self.calls = []

    def _resp(self, method, url, **kw):
        import httpx
        self.calls.append((method, url, kw))
        if url.endswith("/table/T01"):
            return httpx.Response(200, text="<html><head><title>Aisha</title></head><body>fetch('/api/voice/chat')</body></html>")
        if url.endswith("/api/voice/chat"):
            return httpx.Response(200, json={"text": "Okey", "order": [], "echo": kw["json"]})
        if url.endswith("/api/voice/greeting"):
            return httpx.Response(200, json={"text": "Selamat pagi"})
        if url.endswith("/api/voice/say"):
            return httpx.Response(200, content=b"RIFFdata", headers={"content-type": "audio/wav"})
        return httpx.Response(404)

    def get(self, url, **kw):
        return self._resp("GET", url, **kw)

    def request(self, method, url, **kw):
        return self._resp(method, url, **kw)


def _aisha_shop(monkeypatch, shop="vista"):
    from cloudpos import aisha
    fake = _FakeVoice()
    monkeypatch.setattr(aisha, "_http", fake)
    aisha._page_cache.clear()
    aisha._audio_cache.clear()
    s = Shop()
    assert s.put("/api/admin/aisha", {"shop": shop})["shop"] == shop
    return s, fake, s.tables["T1"]["qr_token"]


def test_aisha_is_off_until_the_owner_switches_it_on():
    s = Shop()
    tok = s.tables["T1"]["qr_token"]
    assert client.get(f"/api/q/{tok}").json()["aisha"] is None
    assert client.get(f"/b/vista/table/T1?k={tok}").status_code == 404
    assert client.post(f"/api/aisha/{tok}/voice/chat", json={"message": "teh"}).status_code == 404
    assert client.put("/api/admin/aisha", headers=s.h, json={"shop": "nowhere"}).status_code == 422


def test_aisha_page_and_conversation_are_passed_on_with_this_outlets_shop(monkeypatch):
    s, fake, tok = _aisha_shop(monkeypatch)
    link = client.get(f"/api/q/{tok}").json()["aisha"]
    assert link == f"/b/vista/table/T1?k={tok}"
    page = client.get(link)
    assert page.status_code == 200 and "/api/aisha/" in page.text and "<title>Aisha</title>" in page.text
    assert client.get(f"/b/bistro/table/T1?k={tok}").status_code == 404            # not this outlet's shop
    assert client.get("/b/vista/table/T1?k=wrong").status_code == 404
    # whatever the phone claims, the conversation is for this outlet's shop and is marked as MejaPOS
    r = client.post(f"/api/aisha/{tok}/voice/chat", json={"message": "teh tarik satu", "branch": "bistro", "table_number": "T99", "order": []})
    sent = r.json()["echo"]
    assert sent["branch"] == "vista" and sent["table_number"] == "MP-T1" and sent["message"] == "teh tarik satu"
    assert client.get(f"/api/aisha/{tok}/voice/greeting").json()["text"] == "Selamat pagi"
    assert client.get("/api/voice/say?c=ack_catat,item_teh_tarik").content == b"RIFFdata"
    assert client.get("/api/voice/say?c=../../etc").status_code == 404
    assert client.get(f"/api/aisha/{tok}/branches").json()["branches"][0]["id"] == "vista"


def test_aisha_order_is_booked_in_mejapos_and_never_sent_to_the_voice_service(monkeypatch):
    s, fake, tok = _aisha_shop(monkeypatch)
    body = {"table_number": "T1", "branch": "vista", "client_key": "abc-1", "order_note": "cepat sikit",
            "items": [{"name": "Nasi Goreng Ayam", "qty": 2, "price": 9.5, "modifiers": ["pedas", "tak nak bawang"]},
                      {"name": "teh tarik", "qty": 1, "price": 3.0, "modifiers": ["bungkus"]}]}
    r = client.post(f"/api/aisha/{tok}/voice/order", json=body).json()
    assert r["status"] == "sent" and r["table"] == "T1" and r["total"] == 22.0          # 2 x 9.50 + takeaway teh 3.00
    again = client.post(f"/api/aisha/{tok}/voice/order", json=body).json()               # weak wifi: the phone sends again
    assert again["order_id"] == r["order_id"] and again["duplicate"] is True
    order = s.get(f"/api/till/orders/{r['order_id']}")
    assert order["source"] == "voice" and order["note"] == "cepat sikit" and len(order["items"]) == 2
    assert order["items"][0]["note"] == "pedas, tak nak bawang" and order["items"][1]["takeaway"] is True
    tickets = "\n".join(text_of(j) for j in s.poll())
    assert "VOICE" in tickets.upper() and "pedas, tak nak bawang" in tickets
    assert not any(url.endswith("/api/voice/order") for _, url, _ in fake.calls)         # the real shop's screens never hear of it


def test_aisha_order_with_an_item_not_on_the_outlets_menu_is_refused_whole(monkeypatch):
    s, fake, tok = _aisha_shop(monkeypatch)
    r = client.post(f"/api/aisha/{tok}/voice/order", json={"client_key": "k2", "items": [
        {"name": "Teh Tarik", "qty": 1, "price": 2.5}, {"name": "Mee Bandung Muar", "qty": 1, "price": 9}]}).json()
    assert r["status"] == "error" and "Mee Bandung Muar" in r["message"]
    assert s.get("/api/dashboard")["open"] == []                                          # nothing was booked
    assert any(a["action"] == "voice_refused" for a in s.get("/api/reports/audit"))


def test_copying_aishas_menu_gives_every_item_at_the_shops_exact_price(monkeypatch):
    s, fake, tok = _aisha_shop(monkeypatch)
    from cloudpos import aisha
    menu = aisha.aisha_menu("vista")
    before = s.get("/api/admin/aisha")
    assert before["menu_size"] == len(menu) and before["missing"] == len(menu) - 3 and before["price_differs"] == 3
    r = s.post("/api/admin/aisha/import", {})
    assert r["added"] == len(menu) - 3 and r["repriced"] == 3 and r["missing"] == 0 and r["price_differs"] == 0
    again = s.post("/api/admin/aisha/import", {})                                         # copying twice changes nothing
    assert again["added"] == 0 and again["repriced"] == 0
    items = {i["name"].lower(): i for i in s.get("/api/admin/items")}
    assert len(items) == len(menu)
    for key, row in menu.items():                                                        # every name and price Aisha can say
        assert items[key]["price"] == round(row["price"] * 100), key
        want = round(row["takeaway_price"] * 100) if row.get("takeaway_price") is not None else None
        assert items[key]["takeaway_price"] == want, key
    key = next(k for k, v in menu.items() if v.get("takeaway_price") is not None)
    r = client.post(f"/api/aisha/{tok}/voice/order", json={"client_key": "k3", "items": [
        {"name": key.title(), "qty": 1, "price": menu[key]["takeaway_price"], "modifiers": ["bungkus"]}]}).json()
    assert r["status"] == "sent" and r["total"] == menu[key]["takeaway_price"]


def test_owner_adds_the_four_shops_each_with_its_own_menu_and_prices():
    from cloudpos import aisha
    s = Shop(with_printers=False)
    assert client.post("/api/admin/aisha/shops", headers=s.h, json={"pin": "12"}).status_code == 422
    r = s.post("/api/admin/aisha/shops", {"pin": "4821"})["outlets"]
    assert [o["shop"] for o in r] == ["bistro", "vista", "sek6", "jakel"] and all(o["new"] for o in r)
    me = s.get("/api/me")
    assert len(me["outlets"]) == 5                                                        # the first outlet is left as it was
    assert len(s.get("/api/admin/items")) == 3
    for o in r:
        menu = aisha.aisha_menu(o["shop"])
        oid = next(x["id"] for x in me["outlets"] if x["code"] == o["code"])
        h = {**s.h, "X-Outlet": str(oid)}
        items = {i["name"].lower(): i for i in client.get("/api/admin/items", headers=h).json()}
        assert len(items) == len(menu) == o["total"] == o["added"]
        assert all(items[k]["price"] == round(v["price"] * 100) for k, v in menu.items())
        st = client.get("/api/admin/aisha", headers=h).json()
        assert st["shop"] == o["shop"] and st["missing"] == 0 and st["price_differs"] == 0
    again = s.post("/api/admin/aisha/shops", {"pin": "4821"})["outlets"]                  # pressing it twice makes no second copy
    assert not any(o["new"] or o["added"] or o["repriced"] for o in again) and len(s.get("/api/me")["outlets"]) == 5
    assert Shop(with_printers=False).get("/api/me")["outlets"].__len__() == 1             # another restaurant is not touched


def test_four_shops_button_fills_outlets_the_owner_already_made_under_their_own_spelling():
    s = Shop(with_printers=False)
    for name in ["khulafa vista alam", "Khulafa bistro", "Nasi kandar khulafa sek 7", "Reatoran haji sharfuddin sek 6", "Nasi kandar khulafa du"]:
        s.post("/api/admin/outlets", {"name": name, "pin": "4821"})
    r = s.post("/api/admin/aisha/shops", {"pin": "4821"})["outlets"]
    assert not any(o["new"] for o in r) and len(s.get("/api/me")["outlets"]) == 6          # no second copy of a shop
    assert {o["shop"]: o["name"] for o in r} == {"bistro": "Khulafa bistro", "vista": "khulafa vista alam",
                                                 "sek6": "Reatoran haji sharfuddin sek 6", "jakel": "Nasi kandar khulafa sek 7"}
    assert all(o["added"] == o["total"] > 300 for o in r)
    du = next(x["id"] for x in s.get("/api/me")["outlets"] if x["name"] == "Nasi kandar khulafa du")
    assert client.get("/api/admin/items", headers={**s.h, "X-Outlet": str(du)}).json() == []   # not one of the four: untouched


def test_a_second_outlet_on_bistros_menu_does_not_hide_the_bistro_outlet_from_the_four_shops_button():
    s = Shop(with_printers=False)
    du = s.post("/api/admin/outlets", {"name": "Nasi kandar khulafa du", "pin": "4821"})["id"]
    s.post("/api/admin/outlets", {"name": "Khulafa bistro", "pin": "4821"})
    h = {**s.h, "X-Outlet": str(du)}
    assert client.put("/api/admin/aisha", headers=h, json={"shop": "bistro"}).json()["shop"] == "bistro"
    assert client.post("/api/admin/aisha/import", headers=h, json={}).json()["added"] > 500
    r = s.post("/api/admin/aisha/shops", {"pin": "4821"})["outlets"]
    bistro = {o["name"]: o for o in r if o["shop"] == "bistro"}
    assert set(bistro) == {"Nasi kandar khulafa du", "Khulafa bistro"} and not any(o["new"] for o in bistro.values())
    assert bistro["Khulafa bistro"]["added"] == bistro["Khulafa bistro"]["total"] and bistro["Nasi kandar khulafa du"]["added"] == 0


def test_staff_role_from_another_outlet_is_refused_cleanly_not_a_server_error():
    s = Shop()
    r = client.post("/api/admin/outlets", json={"name": "Sek 6", "pin": "482916"}, headers=s.h)
    h6 = {**s.h, "X-Outlet": str(r.json()["id"])}
    role6 = [x for x in client.get("/api/admin/roles", headers=h6).json() if x["name"] == "Cashier"][0]
    bad = client.post("/api/people/staff", json={"name": "Mahathir", "role_id": role6["id"], "pin": "739215"}, headers=s.h)
    assert bad.status_code == 409 and "Reload" in bad.json()["detail"]
    good = client.post("/api/people/staff", json={"name": "Mahathir", "role_id": role6["id"], "pin": "739215"}, headers=h6)
    assert good.status_code == 200
    assert client.post("/api/till/login", json={"outlet_code": r.json()["code"], "pin": "739215"}).status_code == 200


def test_said_order_becomes_separate_lines_with_counts_bungkus_and_requests_and_adds_nothing_by_itself():
    s = Shop()
    food = [c for c in s.get("/api/admin/categories")][0]["id"]
    for name in ("Teh O Limau Ais", "Mee Goreng", "Kuey Teow Goreng", "Mee Goreng Mamak", "Tosai Biasa", "Tosai Telur",
                 "Sirap Bandung Ais", "Sirap Ais"):
        s.post("/api/admin/items", {"name": name, "category_id": food, "price": 200})
    hear = lambda t, alt=None: s.post("/api/till/hear", {"text": t, "alternatives": alt or []})
    heard = lambda t, alt=None: [(x["qty"], x["name"], x["takeaway"], x["note"]) for x in hear(t, alt)["lines"]]
    assert heard("roti canai dua, teh tarik satu bungkus") == [(2, "Roti Canai", False, ""), (1, "Teh Tarik", True, "")]
    assert heard("dua teh tarik satu roti canai") == [(2, "Teh Tarik", False, ""), (1, "Roti Canai", False, "")]
    assert heard("teh tarek kurang manis") == [(1, "Teh Tarik", False, "kurang manis")]
    assert heard("teh o ais limau 2 tapau") == [(2, "Teh O Limau Ais", True, "")]
    # the owner's own tries: another spelling is still its own line, never a note on the dish before
    assert heard("roti canai satu mi goreng satu") == [(1, "Roti Canai", False, ""), (1, "Mee Goreng", False, "")]
    assert heard("roti canai mee goreng") == [(1, "Roti Canai", False, ""), (1, "Mee Goreng", False, "")]
    assert heard("kuetiau goreng 2 roti kosong satu") == [(2, "Kuey Teow Goreng", False, ""), (1, "Roti Canai", False, "")]
    assert heard("mee goreng basah tak pedas satu") == [(1, "Mee Goreng", False, "basah tak pedas")]
    # "tak nak sayur" is a request for that dish, even though Sayur is on the menu - never a dish of its own
    s.post("/api/admin/items", {"name": "Sayur", "category_id": food, "price": 300})
    s.post("/api/admin/items", {"name": "Maggi Goreng", "category_id": food, "price": 600})
    assert heard("mi goreng tak nak sayur satu maggi goreng tak nak sayur satu") == [
        (1, "Mee Goreng", False, "tak nak sayur"), (1, "Maggi Goreng", False, "tak nak sayur")]
    assert heard("mee goreng tanpa sayur tak pedas 2 bungkus, sayur satu") == [
        (2, "Mee Goreng", True, "tanpa sayur tak pedas"), (1, "Sayur", False, "")]
    # the phone's second guess fits the menu, so it is the one used
    assert heard("kucar goreng satu minggu ring 1", ["kuetiau goreng satu mi goreng 1"]) == [(1, "Kuey Teow Goreng", False, ""), (1, "Mee Goreng", False, "")]
    # a plain name is the plain dish, shown as a guess to check
    r = hear("tosai dua")
    assert [(x["qty"], x["name"], x["guessed"]) for x in r["lines"]] == [(2, "Tosai Biasa", True)]
    # not sure: nothing is guessed, the choices are offered with the count that was said
    r = hear("sirap tiga roti canai")
    assert [x["name"] for x in r["lines"]] == ["Roti Canai"]
    assert r["unsure"][0]["said"] == "sirap" and r["unsure"][0]["qty"] == 3
    assert {"Sirap Ais", "Sirap Bandung Ais"} <= {c["name"] for c in r["unsure"][0]["could_be"]}
    r = hear("kerabu satu")
    assert r["lines"] == [] and r["unsure"][0]["said"] == "kerabu"
    assert s.get("/api/till/orders") == []                    # hearing never opens or adds to a bill


# ------------------------------------------------------------ morning / night shifts and the monthly report

def test_shift_slots_follow_the_7am_and_7pm_times():
    from types import SimpleNamespace
    from datetime import datetime
    o = SimpleNamespace(settings={}, tz_offset_min=480)
    at = lambda day, hh, mm: datetime(2026, 12, day, hh, mm) - timedelta(hours=8)          # local Malaysia time -> UTC
    sl = reports.slot(o, at(18, 7, 0))
    assert (sl["business_day"], sl["period"]) == ("2026-12-18", "Morning") and sl["due_at"] == at(18, 19, 0)
    assert reports.slot(o, at(18, 6, 50))["period"] == "Morning"                            # closed a little early
    sl = reports.slot(o, at(18, 19, 10))
    assert (sl["business_day"], sl["period"]) == ("2026-12-18", "Night") and sl["due_at"] == at(19, 7, 0)
    sl = reports.slot(o, at(19, 2, 0))                                                      # after midnight still the 18th's night
    assert (sl["business_day"], sl["period"]) == ("2026-12-18", "Night")
    o.settings = {"shift_times": "off"}
    sl = reports.slot(o, at(19, 2, 0))
    assert (sl["business_day"], sl["period"], sl["due_at"]) == ("2026-12-19", "", None)


def test_closing_a_shift_opens_the_next_one_and_the_month_report_adds_up(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: "resend")
    monkeypatch.setattr(mailer, "transport", lambda to, subject, text, html, an, at, sender: sent.append((to, subject, text)))
    monkeypatch.setattr(mailer, "deliver_in_background", lambda *a, **k: mailer.deliver(*a, **k))
    s = Shop()
    s.post("/api/till/shift/open", {"opening_float": 30000})
    boot = s.get("/api/till/bootstrap")["shift"]
    assert boot["period"] in ("Morning", "Night") and boot["due_at"].endswith("Z")
    a = s.table_order("T1", [{"item_id": s.nasi, "qty": 1}, {"item_id": s.teh, "qty": 1}])                  # 12.00
    s.post(f"/api/till/orders/{a['id']}/pay", {"payments": [{"method_id": s.methods["QR Pay"], "amount": 1200}]})
    s.post("/api/till/shift/cash", {"kind": "out", "amount": 500, "reason": "Pay to gas", "category": "purchase"})
    s.post("/api/till/shift/cash", {"kind": "bank", "amount": 400, "reason": "Ayam Berlain", "category": "purchase"})    # online: not from the drawer
    s.post("/api/till/shift/cash", {"kind": "bank", "amount": 100, "reason": "Advance to Taj", "category": "staff"})
    s.post("/api/till/shift/cash", {"kind": "bank", "amount": 100, "reason": "x y z", "category": "nonsense"}, 422)
    live = s.get("/api/till/shift")["shift"]
    assert (live["cash_out"], live["online_out"], live["net_after_expenses"]) == (500, 500, 200)
    out = s.post("/api/till/shift/close", {"counted_cash": 29500, "closing_float": 29500})
    assert out["next_shift"]["number"] == 2 and out["summary"]["difference"] == 0                           # online pay-outs left the drawer alone
    assert {r["name"]: r["amount"] for r in out["summary"]["expense_types"]} == {"Supplier / purchase": 900, "Staff (advance, salary)": 100}
    for word in ("EXPENSES AGAINST SALES", "PAID ONLINE - BANK TRANSFER", "Ayam Berlain", "PAID OUT - CASH FROM THE DRAWER", "NET AFTER EXPENSES"):
        assert word in out["text"], word
    assert s.get("/api/till/bootstrap")["shift"]["number"] == 2                                             # selling goes on
    to, subject, text = sent[0]
    assert to == [s.email] and boot["period"].upper() + " SHIFT CLOSE 1" in subject                         # no address list -> the owner
    assert "SALES BY STAFF" in text and "SALES BY TABLE" in text and "SALES BY HOUR" in text and "QR / CARD / ONLINE PAYMENTS" in text
    b = s.table_order("T2", [{"item_id": s.roti, "qty": 2}])                                                # 3.00
    s.post(f"/api/till/orders/{b['id']}/pay", {"payments": [{"method_id": s.methods["Cash"], "amount": 300}]})
    s.post("/api/till/shift/cash", {"kind": "out", "amount": 200, "reason": "pay to GAS"})
    s.post("/api/till/shift/close", {"counted_cash": 29600, "closing_float": 29600})
    month = out["summary"]["business_day"][:7]
    d = s.get("/api/reports/month-report?month=" + month)
    r = d["report"]
    assert (r["total"], r["bills"], r["cash_out"], r["difference"]) == (1500, 2, 700, 0) and len(r["shifts"]) == 2
    assert (r["online_out"], r["expenses"], r["net_after_expenses"]) == (500, 1200, 300)
    assert r["days"][0]["paid_online"] == 500 and "PAID ONLINE - BANK TRANSFER" in d["text"] and "AYAM BERLAIN" in d["text"]
    assert sum(x["total"] for x in r["days"]) == 1500 and sum(x["amount"] for x in r["methods"]) == 1500
    assert r["paid_out"] == [{"name": "PAY TO GAS", "qty": 2, "amount": 700}]
    assert "MONTHLY REPORT" in d["text"] and "PAY TO GAS" in d["text"] and "Roti Canai" in d["text"] and "STAFF MONTHLY SALES" in d["text"]
    n = len(sent)
    assert s.post("/api/reports/month-report/email?month=" + month)["status"] == "sent" and len(sent) == n + 1 and "MONTHLY REPORT" in sent[-1][1]
    s.get("/api/reports/month-report?month=bad", 422)
    # day close no longer waits for the (always open) next shift
    assert s.post("/api/reports/day-close")["summary"]["total"] == 1500
    # shift times can be changed or switched off; nonsense is refused
    assert "07:00" in s.put("/api/admin/settings", {"settings": {"shift_times": "25:00"}}, 422)["detail"]
    s.put("/api/admin/settings", {"settings": {"shift_times": ""}})
    assert s.get("/api/till/bootstrap")["shift"]["due_at"] is None
    assert s.post("/api/till/shift/close", {"counted_cash": 29600})["next_shift"] is None


def test_last_shift_of_the_month_sends_the_monthly_report_once(monkeypatch):
    sent = []
    monkeypatch.setattr(mailer, "configured", lambda: "resend")
    monkeypatch.setattr(mailer, "transport", lambda to, subject, text, html, an, at, sender: sent.append(subject))
    monkeypatch.setattr(mailer, "deliver_in_background", lambda *a, **k: mailer.deliver(*a, **k))
    s = Shop()
    s.post("/api/till/shift/open", {})
    real = reports.slot
    calls = {"n": 0}

    def fake(outlet, at):                      # pretend the shift being closed was last month's night shift
        calls["n"] += 1
        r = dict(real(outlet, at))
        if calls["n"] == 1:
            r["business_day"] = "2026-11-30"
        return r
    monkeypatch.setattr(reports, "slot", fake)
    s.post("/api/till/shift/close", {"counted_cash": 0})
    assert sum("MONTHLY REPORT Nov 2026" in x for x in sent) == 1 and sum("SHIFT CLOSE" in x for x in sent) == 1


def test_accounts_book_turns_payouts_into_vouchers_for_the_auditor():
    import io
    from openpyxl import load_workbook
    s = Shop()
    s.post("/api/admin/payees", {"name": "AYAM BERLIAN", "kind": "purchase", "account_code": "5-10000", "account_name": "Purchases"})
    s.post("/api/admin/payees", {"name": "Gas", "kind": "purchase"})
    assert s.get("/api/till/bootstrap")["payees"] == [{"name": "AYAM BERLIAN", "kind": "purchase"}, {"name": "Gas", "kind": "purchase"}]
    s.post("/api/till/shift/open", {"opening_float": 10000})
    a = s.table_order("T1", [{"item_id": s.nasi, "qty": 1}])                                               # 9.50
    s.post(f"/api/till/orders/{a['id']}/pay", {"payments": [{"method_id": s.methods["QR Pay"], "amount": 950}]})
    s.post("/api/till/shift/cash", {"kind": "bank", "amount": 125462, "reason": "pay to ayam berlain sdn", "category": "purchase"})   # spelling slip
    s.post("/api/till/shift/cash", {"kind": "out", "amount": 46800, "reason": "PAY TO GAS", "category": "purchase"})
    s.post("/api/till/shift/cash", {"kind": "out", "amount": 2000, "reason": "Hardware", "category": "other"})
    month = s.get("/api/till/bootstrap")["shift"]["business_day"][:7]
    b = s.get("/api/reports/accounts?month=" + month)
    p = b["payments"]
    assert [(x["pay_to"], x["from_code"], x["account_code"], x["check"]) for x in p] == [
        ("AYAM BERLIAN", "1-51000", "5-10000", ""), ("Gas", "1-52000", "", "Supplier has no account code"),
        ("cash transaction", "1-52000", "", "Supplier not in the list")]
    assert b["to_check"] == 2 and b["total_paid"] == 174262 and p[0]["voucher"].endswith("-001") and b["receipts"] == []    # shift still open
    s.post("/api/admin/payees", {"name": "Hardware", "kind": "other", "account_code": "6-20000"})          # added later: old entry now matches
    s.post("/api/till/shift/close", {"counted_cash": 0})
    b = s.get("/api/reports/accounts?month=" + month)
    assert b["payments"][2]["pay_to"] == "Hardware" and b["to_check"] == 1
    assert [(r["description"], r["to_code"], r["amount"]) for r in b["receipts"]] == [("Daily sales - QR Pay", "1-51000", 950)]
    assert b["cash_differences"][0]["amount"] == 0 - (10000 - 46800 - 2000)                              # counted 0 against the drawer sum
    r = client.get("/api/reports/accounts.xlsx?month=" + month, headers=s.h)
    assert r.status_code == 200 and "accounts-" in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Bank Payment", "Daily Sales", "Cash Over-Short", "Summary"]
    rows = list(wb["Bank Payment"].iter_rows(values_only=True))
    assert rows[0][:5] == ("Voucher No", "Date", "Account", "Account Name", "Pay To") and rows[1][4] == "AYAM BERLIAN" and rows[1][7] == 1254.62


# ------------------------------------------------------------ Claude (MCP) connection

def _mcp(key, method, params=None, id_=1, ok=200):
    r = client.post("/mcp", json={"jsonrpc": "2.0", "id": id_, "method": method, "params": params or {}},
                    headers={"Authorization": "Bearer " + key})
    assert r.status_code == ok, r.text
    return r.json() if r.content else None


def _tool(key, name, args=None):
    res = _mcp(key, "tools/call", {"name": name, "arguments": args or {}})["result"]
    return res["content"][0]["text"], res["isError"]


def test_claude_key_lets_claude_change_the_menu_and_shows_in_the_audit_log():
    s = Shop(with_printers=False)
    k = s.post("/api/claude-keys", {})
    key = k["key"]
    assert k["command"].startswith("claude mcp add --transport http mejapos ") and key in k["command"]
    assert len(s.get("/api/claude-keys")) == 1

    init = _mcp(key, "initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
    assert init["result"]["protocolVersion"] == "2025-06-18" and "tools" in init["result"]["capabilities"]
    r = client.post("/mcp", json={"jsonrpc": "2.0", "method": "notifications/initialized"}, headers={"Authorization": "Bearer " + key})
    assert r.status_code == 202
    names = {t["name"] for t in _mcp(key, "tools/list")["result"]["tools"]}
    assert {"list_menu", "add_item", "update_item", "sales_report", "monthly_report", "update_settings"} <= names

    text, bad = _tool(key, "update_item", {"item": "teh tarik", "price_rm": 2.8})
    assert not bad and "RM 2.80" in text
    assert next(i for i in s.get("/api/admin/items") if i["id"] == s.teh)["price"] == 280
    text, bad = _tool(key, "add_item", {"name": "Milo Ais", "price_rm": 3.5, "category": "Minuman Sejuk"})
    assert not bad and "Milo Ais" in text
    milo = next(i for i in s.get("/api/admin/items") if i["name"] == "Milo Ais")
    assert milo["price"] == 350 and any(c["name"] == "Minuman Sejuk" and c["id"] == milo["category_id"] for c in s.get("/api/admin/categories"))
    text, bad = _tool(key, "list_menu", {"search": "milo"})
    assert '"price_rm": "3.50"' in text
    text, bad = _tool(key, "delete_item", {"item": "milo"})     # not exact: never deletes a guess
    assert bad
    text, bad = _tool(key, "update_item", {"item": "nasi", "sold_out": True})
    assert not bad and "SOLD OUT" in text
    text, bad = _tool(key, "save_record", {"list": "payees", "fields": {"name": "AYAM BERLIAN", "kind": "purchase", "account_code": "5-10000"}})
    assert not bad and "AYAM BERLIAN" in text
    text, bad = _tool(key, "update_settings", {"settings": {"shift_times": "8:00,20:00"}})
    assert not bad
    text, bad = _tool(key, "get_settings")
    assert "08:00,20:00" in text
    text, bad = _tool(key, "sales_report")
    assert not bad and "total_rm" in text
    text, bad = _tool(key, "update_item", {"item": "kopi o", "price_rm": 2})
    assert bad and "No item" in text
    assert any("(Claude)" in a["who"] and "Teh Tarik" in a["detail"] for a in s.get("/api/reports/audit"))


def test_claude_key_is_needed_and_cannot_make_more_keys_or_reach_other_restaurants():
    a, b = Shop(with_printers=False), Shop(with_printers=False)
    key = a.post("/api/claude-keys", {})["key"]
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers=a.h).status_code == 401  # a dashboard sign-in is not a Claude key
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
    assert client.post("/api/claude-keys", json={}, headers={"Authorization": "Bearer " + key}).status_code == 403
    text, bad = _tool(key, "list_menu", {"outlet": b.code})
    assert bad and "no shop" in text
    kid = a.get("/api/claude-keys")[0]["id"]
    client.delete(f"/api/claude-keys/{kid}", headers=a.h)
    assert client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}, headers={"Authorization": "Bearer " + key}).status_code == 401


def test_claude_can_change_every_shop_at_once():
    s = Shop(with_printers=False)
    second = s.post("/api/admin/outlets", {"name": "Kedai Dua", "pin": "5931"})
    key = s.post("/api/claude-keys", {})["key"]
    text, bad = _tool(key, "list_menu")
    assert bad and "which shop" in text.lower()
    text, bad = _tool(key, "add_item", {"outlet": "all", "name": "Teh O Ais Limau", "price_rm": 3, "category": "Minuman"})
    assert not bad and "Kedai Dua" in text
    h2 = {**s.h, "X-Outlet": str(second["id"])}
    assert any(i["name"] == "Teh O Ais Limau" and i["price"] == 300 for i in client.get("/api/admin/items", headers=h2).json())
    text, bad = _tool(key, "update_item", {"outlet": "all", "item": "Teh O Ais Limau", "price_rm": 3.2})
    assert not bad and text.count("RM 3.20") == 2


def test_claude_connector_link_works_without_a_header_and_is_hidden_in_the_log():
    import logging
    s = Shop(with_printers=False)
    k = s.post("/api/claude-keys", {})
    assert k["link"].endswith("/mcp/" + k["key"])
    path = "/mcp/" + k["key"]
    r = client.post(path, json={"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "list_menu", "arguments": {"search": "teh"}}})
    assert r.status_code == 200 and "Teh Tarik" in r.json()["result"]["content"][0]["text"]
    assert client.post("/mcp/not-a-key", json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"}).status_code == 401
    rec = logging.LogRecord("uvicorn.access", 20, "", 0, '%s - "%s %s HTTP/%s" %d', ("1.2.3.4", "POST", path, "1.1", 200), None)
    for f in logging.getLogger("uvicorn.access").filters:
        f.filter(rec)
    assert k["key"] not in rec.getMessage() and "/mcp/***" in rec.getMessage()


# ------------------------------------------------------------ Owner console (the person who sells MejaPOS)

def _owner_shop(monkeypatch):
    s = Shop(with_printers=False)
    monkeypatch.setenv("CLOUDPOS_OWNER_OUTLETS", s.code)
    return s


def test_owner_console_makes_a_client_who_must_choose_a_password_and_cannot_see_the_console(monkeypatch):
    boss = _owner_shop(monkeypatch)
    assert boss.get("/api/me")["platform"] is True
    r = boss.post("/api/console/clients", {"restaurant": "Restoran Pelanggan", "owner_name": "Ali", "email": "Ali@Client.my",
                                           "plan": "Basic", "monthly_fee": 99, "max_outlets": 1, "paid_until": "2027-01-20"})
    login = r["login"]
    assert login["email"] == "ali@client.my" and len(login["pin"]) == 6 and r["email"]["status"] == "not_set_up"
    t = client.post("/api/auth/login", json={"email": login["email"], "password": login["password"]})
    assert t.status_code == 200
    h = {"Authorization": "Bearer " + t.json()["token"]}
    me = client.get("/api/me", headers=h).json()
    assert me["must_change"] is True and me["platform"] is False
    assert client.get("/api/console/clients", headers=h).status_code == 403
    assert client.post("/api/auth/password", json={"old": login["password"], "new": "my-own-pass-1"}, headers=h).status_code == 200
    assert client.get("/api/me", headers=h).json()["must_change"] is False
    # plan limit: one shop only
    assert client.post("/api/admin/outlets", json={"name": "Cawangan 2", "pin": "5931"}, headers=h).status_code == 409
    # staff can sign in at the till with the PIN that was handed over
    assert client.post("/api/till/login", json={"outlet_code": login["outlet_code"], "pin": login["pin"]}).status_code == 200
    d = boss.get("/api/console/clients")
    row = next(x for x in d["clients"] if x["name"] == "Restoran Pelanggan")
    assert row["monthly_fee"] == 9900 and row["max_outlets"] == 1 and row["paid_until"] == "2027-01-20" and not row["mine"]
    assert next(x for x in d["clients"] if x["mine"])["outlets"][0]["code"] == boss.code
    paid = boss.post(f"/api/console/clients/{row['id']}/paid", {"months": 2})
    assert paid["paid_until"] == "2027-03-20"


def test_paused_client_is_stopped_everywhere_and_support_can_still_help(monkeypatch):
    boss = _owner_shop(monkeypatch)
    monkeypatch.setenv("CLOUDPOS_OWNER_OUTLETS", "")            # let the client sign up the old way for this test
    c = Shop(with_printers=False)
    monkeypatch.setenv("CLOUDPOS_OWNER_OUTLETS", boss.code)
    t = c.get("/api/admin/tables")[0]
    bid = next(x["id"] for x in boss.get("/api/console/clients")["clients"] if c.code in [o["code"] for o in x["outlets"]])
    staff_tok = client.post("/api/till/login", json={"outlet_code": c.code, "pin": "4821"}).json()["token"]
    boss.post(f"/api/console/clients/{bid}/pause")
    assert client.get("/api/me", headers=c.h).status_code == 403
    assert "supplier" in client.get("/api/me", headers=c.h).json()["detail"]
    assert client.get("/api/till/bootstrap", headers={"Authorization": "Bearer " + staff_tok}).status_code == 403
    assert client.post("/api/till/login", json={"outlet_code": c.code, "pin": "4821"}).status_code == 403
    assert client.post("/api/auth/login", json={"email": c.email, "password": "secret-pass-1"}).status_code == 403
    assert client.get(f"/api/q/{t['qr_token']}").status_code == 403
    sup = boss.post(f"/api/console/clients/{bid}/open")["url"].split("#support=")[1]
    hs = {"Authorization": "Bearer " + sup}
    me = client.get("/api/me", headers=hs).json()
    assert me["support"] is True and me["outlet"]["code"] == c.code
    assert client.post("/api/claude-keys", json={}, headers=hs).status_code == 403      # support cannot hand out keys
    assert client.get("/api/console/clients", headers=hs).status_code == 403
    boss.post(f"/api/console/clients/{bid}/resume")
    assert client.get("/api/me", headers=c.h).status_code == 200
    log = c.get("/api/reports/audit")
    assert any("paused" in a["detail"] for a in log) and any("support" in a["detail"] for a in log)
    assert client.post(f"/api/console/clients/{next(x['id'] for x in boss.get('/api/console/clients')['clients'] if x['mine'])}/pause",
                       headers=boss.h).status_code == 409                                   # never pause yourself


def test_sign_up_is_closed_once_there_is_an_owner_and_the_owner_can_open_it(monkeypatch):
    boss = _owner_shop(monkeypatch)
    body = {"email": "new-one@example.com", "password": "secret-pass-1", "restaurant": "Baru", "name": "X", "pin": "4821"}
    limiter.hits.clear()
    assert client.get("/api/auth/config").json()["signup_open"] is False
    r = client.post("/api/auth/signup", json=body)
    assert r.status_code == 403 and "supplier" in r.json()["detail"]
    boss.put("/api/console/settings", {"signup_open": True})
    assert client.post("/api/auth/signup", json=body).status_code == 200
    boss.put("/api/console/settings", {"signup_open": False})


def test_owner_console_tools_show_in_claude_only_for_the_owner(monkeypatch):
    boss = _owner_shop(monkeypatch)
    other = boss.post("/api/console/clients", {"restaurant": "Kedai Lain", "email": "lain@client.my", "monthly_fee": 150})
    bkey = boss.post("/api/claude-keys", {})["key"]
    names = {t["name"] for t in _mcp(bkey, "tools/list")["result"]["tools"]}
    assert {"list_clients", "pause_client", "client_paid"} <= names
    text, bad = _tool(bkey, "list_clients")
    assert not bad and "Kedai Lain" in text and '"monthly_income_rm"' in text
    text, bad = _tool(bkey, "pause_client", {"client": "kedai lain"})
    assert not bad and "PAUSED" in text
    text, bad = _tool(bkey, "resume_client", {"client": "lain@client.my"})
    assert not bad and '"active"' in text
    assert client.post("/api/console/clients", json={"restaurant": "X", "email": "x@y.my"},
                       headers={"Authorization": "Bearer " + bkey}).status_code == 403    # passwords never go through Claude
    # a client's own Claude key does not see or reach the console
    lg = other["login"]
    tok = client.post("/api/auth/login", json={"email": lg["email"], "password": lg["password"]}).json()["token"]
    ckey = client.post("/api/claude-keys", json={}, headers={"Authorization": "Bearer " + tok}).json()["key"]
    assert "list_clients" not in {t["name"] for t in _mcp(ckey, "tools/list")["result"]["tools"]}
    res = _mcp(ckey, "tools/call", {"name": "list_clients", "arguments": {}})
    assert "error" in res
