# tests/test_apps.py
"""Staff screens install as apps: manifests, icons, offline page, install page."""
from unittest.mock import patch, MagicMock
import os
import pytest
from fastapi.testclient import TestClient


@pytest.fixture(scope="module")
def client():
    with patch("main.Thread") as mock_thread, patch("main.requests") as mock_req:
        mock_thread.return_value.start.return_value = None
        mock_req.post.return_value = MagicMock(text='{"ok": true}', json=lambda: {"ok": True})
        from main import app
        with TestClient(app) as c:
            yield c


@pytest.mark.parametrize("app,page", [("cashier", "cashier"), ("kitchen", "dashboard"), ("board", "board"),
                                      ("manager", "manager"), ("staff", "staff")])
def test_each_screen_is_an_app(client, app, page):
    m = client.get(f"/manifest/{app}.webmanifest").json()
    assert m["start_url"].startswith(m["start_url"].split("?")[0]) and m["display"] in ("standalone", "fullscreen")
    for icon in m["icons"]:
        assert os.path.exists(icon["src"].lstrip("/")), icon["src"]
    html = open(f"static/{page}.html").read()
    assert f"/manifest/{app}.webmanifest" in html and 'data-app="' + app + '"' in html
    assert client.get(f"/apps/qr/{app}.png").headers["content-type"] == "image/png"


def test_worker_offline_and_install_page(client):
    assert "caches" in client.get("/sw.js").text
    assert "Tiada sambungan" in client.get("/offline").text
    assert client.get("/apps").status_code == 200
    assert client.get("/manifest/nope.webmanifest").status_code == 404


def test_customer_page_is_not_an_app():
    assert "manifest" not in open("static/voice.html").read()


def test_android_app_download(client):
    r = client.get("/download/khulafa-cashier.apk")
    assert r.status_code == 200 and r.headers["content-type"] == "application/vnd.android.package-archive"
    assert r.content[:2] == b"PK" and len(r.content) > 10000
    assert client.get("/apps/qr/apk.png").headers["content-type"] == "image/png"
    assert "/download/khulafa-cashier.apk" in client.get("/apps").text
