"""MejaPOS web app.  Start:  uvicorn cloudpos.app:app --host 0.0.0.0 --port $PORT"""
from __future__ import annotations

import os
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles

from . import aisha, api_admin, api_io, api_till, console, mcp_server
from .database import init_db

HERE = Path(__file__).parent
STATIC = HERE / "static"
BRAND = os.environ.get("CLOUDPOS_BRAND", "MejaPOS")


@asynccontextmanager
async def lifespan(_: FastAPI):
    init_db()
    yield


app = FastAPI(title=BRAND, docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)
app.include_router(api_io.router)
app.include_router(api_till.router)
app.include_router(aisha.router)
app.include_router(mcp_server.router)
app.include_router(console.router)
app.include_router(api_admin.router)        # last: it has the catch-all /api/admin/{list}
app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.middleware("http")
async def headers(request: Request, call_next):
    resp = await call_next(request)
    resp.headers.setdefault("X-Content-Type-Options", "nosniff")
    resp.headers.setdefault("Referrer-Policy", "no-referrer")
    resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    if request.url.path.startswith("/api/") or request.url.path in ("/", "/till", "/manual") or request.url.path.startswith("/q/"):
        resp.headers["Cache-Control"] = "no-store"
    return resp


@app.exception_handler(Exception)
async def crash(request: Request, exc: Exception):
    import logging
    logging.getLogger("cloudpos").exception("Unhandled error on %s", request.url.path)
    return JSONResponse({"detail": "Something went wrong on the server. Nothing was saved. Please try again."}, status_code=500)


def _page(name: str) -> FileResponse:
    return FileResponse(STATIC / name, media_type="text/html")


@app.get("/")
def page_dashboard():
    return _page("dashboard.html")


@app.get("/till")
def page_till():
    return _page("till.html")


@app.get("/q/{token}")
def page_qr(token: str):
    return _page("qr.html")


@app.get("/manual")
def page_manual():
    return _page("manual.html")


@app.get("/download/mejapos.apk")
def apk():
    f = STATIC / "download" / "mejapos.apk"
    if not f.exists():
        raise HTTPException(404, "The app file is not on this server yet")
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="mejapos.apk")


@app.get("/download/mejapos-admin.apk")
def admin_apk():
    f = STATIC / "download" / "mejapos-admin.apk"
    if not f.exists():
        raise HTTPException(404, "The app file is not on this server yet")
    return FileResponse(f, media_type="application/vnd.android.package-archive", filename="mejapos-admin.apk")


@app.get("/healthz")
def health():
    return {"ok": True, "brand": BRAND}
