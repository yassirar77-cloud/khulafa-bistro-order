"""Staff screens as installable apps (cashier, kitchen, TV board, manager, staff links).

Open /apps on the tablet, phone or PC and press "Pasang" (Install): each screen gets
its own icon and opens full screen like an app, without the browser bar. Nothing to
download from an app store; an update to the website reaches every installed app.
"""
from __future__ import annotations

import io

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response

router = APIRouter()

APPS = {
    "cashier": {"name": "Khulafa Cashier", "short": "Cashier", "path": "/cashier", "color": "#16a34a",
                "what": "Order suara pelanggan masuk di sini, dengan loceng. Untuk tablet di kaunter."},
    "kitchen": {"name": "Khulafa Dapur", "short": "Dapur", "path": "/dashboard", "color": "#ea580c",
                "what": "Semua order ikut giliran. Masak → Siap → Dah hantar. Untuk skrin dapur."},
    "board": {"name": "Khulafa TV", "short": "TV", "path": "/board", "color": "#2563eb",
              "what": "Nombor order yang sedang disediakan dan sudah sedia. Untuk TV pelanggan."},
    "manager": {"name": "Khulafa Manager", "short": "Manager", "path": "/manager", "color": "#7c3aed",
                "what": "Jualan hari ini, 7 hari, menu paling laris. Untuk telefon pengurus."},
    "staff": {"name": "Khulafa Staff", "short": "Staff", "path": "/staff", "color": "#0f766e",
              "what": "Semua pautan staf dan meja di satu tempat."},
}


def manifest(app: str, shop: dict | None = None) -> dict:
    """The install details of a staff screen. For a subscriber shop's cashier screen the app
    carries the shop's own name and opens that shop, so its icon reads "Restoran Ali"."""
    a = APPS[app]
    if shop and app == "cashier":
        out = manifest(app)
        out.update({
            "id": f"/app/cashier/{shop['code']}",
            "name": shop["name"],
            "short_name": shop["name"][:24],
            "description": f"Order suara pelanggan {shop['name']} masuk di sini, dengan loceng.",
            "start_url": f"/cashier?branch={shop['code']}&app=cashier",
            "theme_color": "#0f766e",
            "icons": [{"src": f"/static/icons/aisha-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": "any"}
                      for s in (192, 512)],
        })
        return out
    icons = [{"src": f"/static/icons/{app}-{s}.png", "sizes": f"{s}x{s}", "type": "image/png", "purpose": p}
             for s in (192, 512) for p in ("any", "maskable")]
    return {
        "id": f"/app/{app}",
        "name": a["name"],
        "short_name": a["short"],
        "description": a["what"],
        "start_url": f"{a['path']}?app={app}",
        "scope": "/",
        "display": "fullscreen" if app == "board" else "standalone",
        "background_color": "#101418",
        "theme_color": a["color"],
        "lang": "ms",
        "icons": icons,
    }


@router.get("/manifest/{app}.webmanifest")
def app_manifest(app: str, branch: str | None = None):
    if app not in APPS:
        raise HTTPException(status_code=404, detail="No such app")
    import branches
    shop = branches.shop(branch) if branch else None
    return JSONResponse(manifest(app, shop), media_type="application/manifest+json",
                        headers={"Cache-Control": "no-cache" if shop else "public, max-age=3600"})


SERVICE_WORKER = """// Khulafa staff apps. Pages always come fresh from the server (never an old copy);
// only when the internet is down a clear "no connection" page is shown, and it retries by itself.
const OFFLINE = '/offline';
self.addEventListener('install', e => {
  e.waitUntil(caches.open('khulafa-v1').then(c => c.add(new Request(OFFLINE, {cache: 'reload'}))));
  self.skipWaiting();
});
self.addEventListener('activate', e => e.waitUntil(self.clients.claim()));
self.addEventListener('fetch', e => {
  if (e.request.mode !== 'navigate') return;          // orders, sounds, pictures: straight to the server
  e.respondWith(fetch(e.request).catch(() => caches.match(OFFLINE)));
});
"""


@router.get("/sw.js")
def service_worker():
    return Response(SERVICE_WORKER, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@router.get("/offline")
def offline_page():
    return HTMLResponse("""<!DOCTYPE html><html lang="ms"><head><meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1"><title>Tiada internet</title>
<style>body{margin:0;height:100vh;display:flex;align-items:center;justify-content:center;background:#101418;color:#eef1f5;
font-family:system-ui,sans-serif;text-align:center}b{font-size:28px;display:block;margin-bottom:10px}span{color:#9aa5b4}</style>
</head><body><div><b>📶 Tiada sambungan internet</b><span>Cuba semula sendiri setiap 5 saat…</span></div>
<script>setInterval(() => fetch('/api/kds/config', {cache: 'no-store'}).then(r => r.ok && location.reload()).catch(() => {}), 5000);</script>
</body></html>""", headers={"Cache-Control": "no-cache"})


@router.get("/apps/qr/{app}.png")
def app_qr(app: str, request: Request):
    if app not in APPS and app != "apk":
        raise HTTPException(status_code=404, detail="No such app")
    import qrcode
    base = str(request.base_url).rstrip("/")
    if request.headers.get("x-forwarded-proto") == "https":
        base = base.replace("http://", "https://", 1)
    target = "/download/khulafa-cashier.apk" if app == "apk" else f"{APPS[app]['path']}?install=1"
    img = qrcode.make(f"{base}{target}", box_size=8, border=2)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return Response(buf.getvalue(), media_type="image/png", headers={"Cache-Control": "public, max-age=3600"})


@router.get("/download/khulafa-cashier.apk")
def cashier_apk():
    """The Android cashier app (built from android/ with android/build.sh)."""
    return FileResponse("static/download/khulafa-cashier.apk", media_type="application/vnd.android.package-archive",
                        filename="khulafa-cashier.apk", headers={"Cache-Control": "no-cache"})


@router.get("/download/aisha-cashier.apk")
def aisha_cashier_apk():
    """The Android cashier app for restaurants that subscribe to Aisha (android/build.sh with FLAVOR=aisha):
    its own name, icon and package, and a first screen that asks for the restaurant code."""
    return FileResponse("static/download/aisha-cashier.apk", media_type="application/vnd.android.package-archive",
                        filename="aisha-cashier.apk", headers={"Cache-Control": "no-cache"})


_ICON = {"Cache-Control": "public, max-age=86400"}


@router.get("/favicon.ico")
def favicon():
    """Browsers ask for this on every page; give them the shop icon instead of a 'not found'."""
    return FileResponse("static/icons/staff-192.png", media_type="image/png", headers=_ICON)


@router.get("/apple-touch-icon.png")
@router.get("/apple-touch-icon-precomposed.png")
def apple_touch_icon():
    """iPhones ask for this when a page is added to the Home Screen."""
    return FileResponse("static/icons/staff-apple.png", media_type="image/png", headers=_ICON)


@router.get("/apps")
def apps_page():
    return FileResponse("static/apps.html")
