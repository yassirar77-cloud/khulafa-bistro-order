"""MejaPOS for Claude: a small MCP server at /mcp, so the owner can read and change the shops from Claude.

The owner makes a "Claude key" in the dashboard (Settings > Connect Claude) and adds it to Claude Code:

    claude mcp add --transport http mejapos https://<site>/mcp --header "Authorization: Bearer <key>"

Every tool goes through the normal MejaPOS API with that key, so the same checks, limits and audit log apply
as when the owner clicks in the dashboard. Staff PINs and sign-in keys cannot be changed from here.
"""
from __future__ import annotations

import json
import logging
import re

import httpx
from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from . import models as m
from . import printing
from .database import SessionLocal, get_db, now
from .security import Ctx, ctx, is_platform_owner, issue_token, sha

router = APIRouter()


class _HideKey(logging.Filter):
    """The connector link holds the key: never write it to the server log."""
    def filter(self, record):
        if isinstance(record.args, tuple):
            record.args = tuple(re.sub(r"/mcp/[^\s?\"]+", "/mcp/***", a) if isinstance(a, str) else a for a in record.args)
        return True


logging.getLogger("uvicorn.access").addFilter(_HideKey())

KEY_KIND = "claude"
VERSION = "1.0"
PROTOCOLS = ("2025-06-18", "2025-03-26", "2024-11-05")
LISTS = ["items", "categories", "taxes", "addon-groups", "addons", "sections", "tables", "stations", "printers",
         "payment-methods", "platforms", "payees", "report-emails", "roles"]
MONEY_FIELDS = {"price", "takeaway_price"}    # stored in sen; Claude talks in RM

INSTRUCTIONS = (
    "MejaPOS is the cloud till of this restaurant business. Money in every tool is in RM (ringgit), e.g. 8.50. "
    "Most tools take `outlet`: the shop's name, part of it, or its code (see list_outlets). "
    "Menu tools also accept outlet \"all\" to change every shop at once. "
    "Before changing or deleting anything, say what you will change and in which shop. "
    "Changes go live on the tills within a minute and are written to the shop's audit log as '<owner> (Claude)'."
)


class ToolError(Exception):
    pass


# ------------------------------------------------------------ talking to the MejaPOS API

class Api:
    def __init__(self, token: str, owner: bool = False):
        self.token = token
        self.owner = owner
        self._outlets = None

    async def call(self, method: str, path: str, outlet: dict | None = None, body=None, params=None):
        from .app import app      # here, not at the top: app.py imports this module
        headers = {"Authorization": f"Bearer {self.token}"}
        if outlet:
            headers["X-Outlet"] = str(outlet["id"])
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://mejapos.local", timeout=60) as cl:
            r = await cl.request(method, path, headers=headers, json=body, params=params)
        if r.status_code >= 400:
            try:
                msg = r.json().get("detail")
            except Exception:
                msg = r.text[:300]
            raise ToolError(f"{(outlet or {}).get('name', 'MejaPOS')}: {msg if isinstance(msg, str) else json.dumps(msg)}")
        return r.json() if r.content else None

    async def outlets(self) -> list[dict]:
        if self._outlets is None:
            self._outlets = (await self.call("GET", "/api/me"))["outlets"]
        return self._outlets

    async def pick(self, name, allow_all: bool = False) -> list[dict]:
        outs = await self.outlets()
        shops = ", ".join(f"{o['name']} ({o['code']})" for o in outs)
        key = str(name or "").strip().lower()
        if not key:
            if len(outs) == 1:
                return outs
            raise ToolError(f"Say which shop (outlet). The shops are: {shops}" + (', or "all"' if allow_all else ""))
        if key == "all":
            if not allow_all:
                raise ToolError(f"Pick one shop for this. The shops are: {shops}")
            return outs
        for o in outs:
            if key in (o["code"].lower(), str(o["id"]), o["name"].lower()):
                return [o]
        hits = [o for o in outs if key in o["name"].lower()]
        if len(hits) == 1:
            return hits
        if not hits:
            words = key.split()
            hits = [o for o in outs if all(w in o["name"].lower() for w in words)]
            if len(hits) == 1:
                return hits
        raise ToolError(f'"{name}" matches {"no shop" if not hits else "more than one shop"}. The shops are: {shops}')

    async def one(self, name) -> dict:
        return (await self.pick(name))[0]


def sen(rm, field="price") -> int:
    try:
        v = round(float(rm) * 100)
    except (TypeError, ValueError):
        raise ToolError(f"{field} must be a number in RM, like 8.50")
    if v < 0:
        raise ToolError(f"{field} cannot be below zero")
    return v


def rm(v) -> str | None:
    return None if v is None else f"{v / 100:.2f}"


def find(rows: list[dict], what, label: str, key: str = "name") -> dict:
    """A row by id, exact name, or a name part that fits only one."""
    s = str(what if what is not None else "").strip()
    if not s:
        raise ToolError(f"Say which {label}")
    if s.isdigit():
        for r in rows:
            if r["id"] == int(s):
                return r
    low = s.lower()
    for r in rows:
        if str(r.get(key) or "").lower() == low:
            return r
    hits = [r for r in rows if low in str(r.get(key) or "").lower()]
    if len(hits) == 1:
        return hits[0]
    if hits:
        raise ToolError(f'"{s}" fits more than one {label}: ' + ", ".join(str(r[key]) for r in hits[:15]) + ". Use the exact name or the id.")
    raise ToolError(f'No {label} called "{s}"')


def menu_rows(items, cats) -> list[dict]:
    cname = {c["id"]: c["name"] for c in cats}
    return [{"id": i["id"], "name": i["name"], "category": cname.get(i["category_id"], ""), "price_rm": rm(i["price"]),
             "takeaway_price_rm": rm(i["takeaway_price"]), "sold_out": i["sold_out"], "aliases": i.get("aliases") or ""}
            for i in items]


# ------------------------------------------------------------ the tools

def S(props: dict, required=()):
    return {"type": "object", "properties": props, "required": list(required), "additionalProperties": False}


OUTLET = {"type": "string", "description": "Shop name, part of it, or its code. Leave out if there is only one shop."}
OUTLET_ALL = {"type": "string", "description": 'Shop name, part of it, or its code, or "all" for every shop.'}
MONTH = {"type": "string", "description": "Month like 2026-12. Leave out for this month."}

TOOLS: dict[str, dict] = {}


def tool(name: str, description: str, schema: dict, write: bool = False):
    def wrap(fn):
        TOOLS[name] = {"fn": fn, "def": {"name": name, "description": description, "inputSchema": schema,
                                         "annotations": {"readOnlyHint": not write, "destructiveHint": name.startswith("delete")}}}
        return fn
    return wrap


@tool("list_outlets", "List the shops (outlets) of this business with their codes.", S({}))
async def t_outlets(api: Api, a: dict):
    return [{"name": o["name"], "code": o["code"]} for o in await api.outlets()]


@tool("list_menu", "Show a shop's menu: every item with category, price (RM), takeaway price, sold out, voice aliases. "
      "Use `search` to see only items whose name contains it.",
      S({"outlet": OUTLET, "search": {"type": "string"}, "category": {"type": "string"}}))
async def t_menu(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    rows = menu_rows(await api.call("GET", "/api/admin/items", o), await api.call("GET", "/api/admin/categories", o))
    if a.get("search"):
        rows = [r for r in rows if a["search"].lower() in r["name"].lower()]
    if a.get("category"):
        rows = [r for r in rows if a["category"].lower() in r["category"].lower()]
    return {"outlet": o["name"], "count": len(rows), "items": rows}


async def _category(api: Api, o: dict, name: str) -> int:
    cats = await api.call("GET", "/api/admin/categories", o)
    for c in cats:
        if c["name"].lower() == name.strip().lower():
            return c["id"]
    return (await api.call("POST", "/api/admin/categories", o, {"name": name.strip(), "sort": len(cats) + 1}))["id"]


@tool("add_item", "Add a food or drink to the menu. The category is made if it does not exist yet. "
      'outlet "all" adds it to every shop.',
      S({"outlet": OUTLET_ALL, "name": {"type": "string"}, "price_rm": {"type": "number"},
         "category": {"type": "string", "description": "e.g. Drinks, Roti, Nasi"},
         "takeaway_price_rm": {"type": "number", "description": "Only if takeaway costs different"},
         "aliases": {"type": "string", "description": "Other names staff say for it, comma separated (helps voice ordering)"}},
        ["name", "price_rm", "category"]), write=True)
async def t_add_item(api: Api, a: dict):
    done = []
    for o in await api.pick(a.get("outlet"), allow_all=True):
        body = {"name": str(a["name"]).strip(), "price": sen(a["price_rm"]), "category_id": await _category(api, o, a["category"])}
        if a.get("takeaway_price_rm") is not None:
            body["takeaway_price"] = sen(a["takeaway_price_rm"], "takeaway price")
        if a.get("aliases"):
            body["aliases"] = a["aliases"]
        row = await api.call("POST", "/api/admin/items", o, body)
        done.append(f"{o['name']}: added {row['name']} RM {rm(row['price'])} (id {row['id']})")
    return done


@tool("update_item", "Change a menu item: price, takeaway price, sold out on/off, name, category or voice aliases. "
      'Find it by exact name, part of the name, or id. outlet "all" changes it in every shop that has it.',
      S({"outlet": OUTLET_ALL, "item": {"type": "string", "description": "Item name or id"},
         "price_rm": {"type": "number"}, "takeaway_price_rm": {"type": ["number", "null"], "description": "null = same as normal price"},
         "sold_out": {"type": "boolean"}, "new_name": {"type": "string"}, "category": {"type": "string"},
         "aliases": {"type": "string"}}, ["item"]), write=True)
async def t_update_item(api: Api, a: dict):
    outs = await api.pick(a.get("outlet"), allow_all=True)
    done, missing = [], []
    for o in outs:
        items = await api.call("GET", "/api/admin/items", o)
        try:
            it = find(items, a["item"], "item")
        except ToolError as e:
            if len(outs) == 1:
                raise
            missing.append(f"{o['name']}: {e}")
            continue
        body = {}
        if a.get("price_rm") is not None:
            body["price"] = sen(a["price_rm"])
        if "takeaway_price_rm" in a:
            body["takeaway_price"] = None if a["takeaway_price_rm"] is None else sen(a["takeaway_price_rm"], "takeaway price")
        if a.get("sold_out") is not None:
            body["sold_out"] = bool(a["sold_out"])
        if a.get("new_name"):
            body["name"] = a["new_name"].strip()
        if a.get("category"):
            body["category_id"] = await _category(api, o, a["category"])
        if a.get("aliases") is not None:
            body["aliases"] = a["aliases"]
        if not body:
            raise ToolError("Nothing to change: give a new price, sold_out, new_name, category or aliases")
        row = await api.call("PUT", f"/api/admin/items/{it['id']}", o, body)
        done.append(f"{o['name']}: {row['name']} RM {rm(row['price'])}" + (" SOLD OUT" if row["sold_out"] else ""))
    return {"changed": done, "not_found": missing}


@tool("delete_item", "Remove an item from the menu (old bills keep it). Find it by exact name or id.",
      S({"outlet": OUTLET_ALL, "item": {"type": "string"}}, ["item"]), write=True)
async def t_delete_item(api: Api, a: dict):
    outs = await api.pick(a.get("outlet"), allow_all=True)
    done, missing = [], []
    for o in outs:
        items = await api.call("GET", "/api/admin/items", o)
        s = str(a["item"]).strip().lower()
        hit = [i for i in items if i["name"].lower() == s or str(i["id"]) == s]   # exact only: never remove a guess
        if not hit:
            if len(outs) == 1:
                raise ToolError(f'No item called exactly "{a["item"]}" in {o["name"]}. Check with list_menu.')
            missing.append(o["name"])
            continue
        await api.call("DELETE", f"/api/admin/items/{hit[0]['id']}", o)
        done.append(f"{o['name']}: removed {hit[0]['name']}")
    return {"removed": done, "not_in": missing}


@tool("list_records", "List one of the shop's setting lists: " + ", ".join(LISTS) + ". Prices are in RM.",
      S({"outlet": OUTLET, "list": {"type": "string", "enum": LISTS}}, ["list"]))
async def t_list(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    rows = await api.call("GET", f"/api/admin/{_list(a)}", o)
    for r in rows:
        for k in MONEY_FIELDS | {"price"}:
            if k in r and isinstance(r[k], int):
                r[k + "_rm"] = rm(r.pop(k))
    return {"outlet": o["name"], "list": a["list"], "rows": rows}


def _list(a: dict) -> str:
    if a.get("list") not in LISTS:
        raise ToolError("list must be one of: " + ", ".join(LISTS))
    return a["list"]


def _fields(f: dict) -> dict:
    out = {}
    for k, v in (f or {}).items():
        if k.endswith("_rm"):
            out[k[:-3]] = None if v is None else sen(v, k)
        else:
            out[k] = v
    return out


@tool("save_record", "Add a row to one of the setting lists, or change one (give `id`). `fields` uses the same names "
      "list_records shows; money fields end in _rm (e.g. price_rm for addons). Examples: tables {name, seats}, "
      "payees {name, kind: purchase|staff|other, account_code, account_name}, report-emails {email, shift_close, day_close}, "
      "taxes {name, rate_bp (600 = 6%)}, payment-methods {name, kind: cash|qr|card|ewallet|platform|other}.",
      S({"outlet": OUTLET_ALL, "list": {"type": "string", "enum": LISTS}, "id": {"type": "integer"}, "fields": {"type": "object"}},
        ["list", "fields"]), write=True)
async def t_save(api: Api, a: dict):
    name = _list(a)
    outs = await api.pick(a.get("outlet"), allow_all=not a.get("id"))
    done = []
    for o in outs:
        if a.get("id"):
            row = await api.call("PUT", f"/api/admin/{name}/{int(a['id'])}", o, _fields(a["fields"]))
        else:
            row = await api.call("POST", f"/api/admin/{name}", o, _fields(a["fields"]))
        done.append({"outlet": o["name"], "saved": {k: v for k, v in row.items() if k != "qr_token"}})
    return done


@tool("delete_record", "Remove a row (by id) from one of the setting lists. Use list_records first to get the id.",
      S({"outlet": OUTLET, "list": {"type": "string", "enum": LISTS}, "id": {"type": "integer"}}, ["list", "id"]), write=True)
async def t_delete(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    await api.call("DELETE", f"/api/admin/{_list(a)}/{int(a['id'])}", o)
    return f"{o['name']}: removed {a['list']} row {a['id']}"


@tool("sales_report", "Sales for a period: total, bills, payment methods, best items, by hour. "
      'Dates like 2026-12-20; leave out for today. outlet "all" gives every shop and a grand total.',
      S({"outlet": OUTLET_ALL, "date_from": {"type": "string"}, "date_to": {"type": "string"}}))
async def t_sales(api: Api, a: dict):
    out, grand, bills = [], 0, 0
    params = {k: a[k] for k in ("date_from", "date_to") if a.get(k)}
    for o in await api.pick(a.get("outlet"), allow_all=True):
        r = await api.call("GET", "/api/reports/sales", o, params=params)
        grand += r.get("total") or 0
        bills += r.get("bills") or 0
        out.append({"outlet": o["name"], "from": r["date_from"], "to": r["date_to"], "total_rm": rm(r.get("total")),
                    "bills": r.get("bills"), "methods": [{"name": x["name"], "rm": rm(x["amount"])} for x in r.get("methods", [])],
                    "top_items": [{"name": x["name"], "qty": x.get("qty"), "rm": rm(x.get("amount"))} for x in (r.get("items") or [])[:15]],
                    "days": [{"day": d["day"], "bills": d["bills"], "rm": rm(d["total"])} for d in r.get("days", [])]})
    return {"shops": out, "all_shops_total_rm": rm(grand), "all_shops_bills": bills} if len(out) > 1 else out[0]


@tool("shifts", "List a shop's closed shifts (newest first) with sales and cash over/short, or the open ones.",
      S({"outlet": OUTLET, "running": {"type": "boolean", "description": "true = shifts open now"}}))
async def t_shifts(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    rows = await api.call("GET", "/api/reports/shifts", o, params={"running": 1 if a.get("running") else 0})
    return {"outlet": o["name"], "shifts": [{"id": r["id"], "number": r["number"], "day": r.get("business_day"), "period": r.get("period"),
                                             "closed_at": r["closed_at"], "closed_by": r["closed_by"], "sales_rm": rm(r["total"]),
                                             "bills": r["bills"], "cash_over_short_rm": rm(r["difference"])} for r in rows[:30]]}


@tool("shift_report", "The full closing report of one shift (as printed and e-mailed). Get the id from `shifts`.",
      S({"outlet": OUTLET, "shift_id": {"type": "integer"}}, ["shift_id"]))
async def t_shift(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    return (await api.call("GET", f"/api/reports/shifts/{int(a['shift_id'])}", o))["text"]


@tool("monthly_report", "The monthly report of a shop: day by day sales, expenses, net, cash over/short. "
      "email=true also e-mails it to the shop's report addresses.",
      S({"outlet": OUTLET, "month": MONTH, "email": {"type": "boolean"}}), write=True)
async def t_month(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    p = {"month": a["month"]} if a.get("month") else None
    text = (await api.call("GET", "/api/reports/month-report", o, params=p))["text"]
    if a.get("email"):
        x = await api.call("POST", "/api/reports/month-report/email", o, params=p)
        text += f"\n\nE-mail: {x['status']}" + (f" to {x['to']}" if x.get("to") else "") + (f" ({x['error']})" if x.get("error") else "")
    return text


@tool("accounts_for_auditor", "The month's pay-outs and daily sales as accounting vouchers (the same as the auditor Excel), "
      "with the entries that still need a supplier or account code.",
      S({"outlet": OUTLET, "month": MONTH}))
async def t_accounts(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    b = await api.call("GET", "/api/reports/accounts", o, params={"month": a["month"]} if a.get("month") else None)
    pay = [{k: (rm(v) if k == "amount" else v) for k, v in p.items()} for p in b.get("payments", [])]
    rec = [{k: (rm(v) if k == "amount" else v) for k, v in p.items()} for p in b.get("receipts", [])]
    return {"outlet": o["name"], "month": b.get("month"), "total_paid_rm": rm(b.get("total_paid")), "total_received_rm": rm(b.get("total_received")),
            "need_checking": b.get("to_check"), "open_shifts": b.get("open_shifts"), "payments": pay, "receipts": rec,
            "excel": "Download it in the dashboard: Reports > Accounts for auditor > Download Excel"}


@tool("get_settings", "A shop's details and till settings (name, address, phone, shift times, receipt text, account codes ...).",
      S({"outlet": OUTLET}))
async def t_get_settings(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    me = (await api.call("GET", "/api/me", o))["outlet"]
    return {k: me[k] for k in ("name", "code", "address", "phone", "currency", "settings")}


@tool("update_settings", "Change a shop's name, address, phone and/or till settings (only the keys you give change; "
      'see get_settings for the keys, e.g. {"shift_times": "07:00,19:00"}). outlet "all" changes every shop.',
      S({"outlet": OUTLET_ALL, "name": {"type": "string"}, "address": {"type": "string"}, "phone": {"type": "string"},
         "settings": {"type": "object"}}), write=True)
async def t_set_settings(api: Api, a: dict):
    outs = await api.pick(a.get("outlet"), allow_all=True)
    if a.get("name") and len(outs) > 1:
        raise ToolError("Rename one shop at a time")
    body = {k: a[k] for k in ("name", "address", "phone", "settings") if k in a}
    if not body:
        raise ToolError("Nothing to change")
    for o in outs:
        await api.call("PUT", "/api/admin/settings", o, body)
    return "Saved for " + ", ".join(o["name"] for o in outs)


@tool("list_staff", "List a shop's staff and their roles (PINs are never shown or changed from Claude).",
      S({"outlet": OUTLET}))
async def t_staff(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    return {"outlet": o["name"], "staff": [{"name": s["name"], "role": s["role"]} for s in await api.call("GET", "/api/people/staff", o)]}


@tool("audit_log", "The last changes and money actions in a shop: who changed prices, voided items, paid out cash.",
      S({"outlet": OUTLET}))
async def t_audit(api: Api, a: dict):
    o = await api.one(a.get("outlet"))
    rows = await api.call("GET", "/api/reports/audit", o)
    return {"outlet": o["name"], "log": [{**r, "amount": rm(r["amount"]) if isinstance(r.get("amount"), int) else r.get("amount")} for r in rows[:80]]}


# ------------------------------------------------------------ Owner console (only listed for the MejaPOS owner)

OWNER_TOOLS = {"list_clients", "update_client", "pause_client", "resume_client", "client_paid"}


async def _find_client(api: Api, who) -> dict:
    rows = [r for r in (await api.call("GET", "/api/console/clients"))["clients"] if not r["mine"]]
    s = str(who or "").strip().lower()
    for r in rows:
        if str(r["id"]) == s or r["name"].lower() == s or any(o["code"].lower() == s for o in r["outlets"]) \
                or any(u["email"] == s for u in r["owners"]):
            return r
    hits = [r for r in rows if s and s in r["name"].lower()]
    if len(hits) == 1:
        return hits[0]
    raise ToolError(f'"{who}" matches {"more than one client" if hits else "no client"}. Clients: ' + ", ".join(r["name"] for r in rows))


def _client_view(r: dict) -> dict:
    return {"id": r["id"], "name": r["name"], "status": "PAUSED" if r["status"] == "suspended" else "active",
            "plan": r["plan"], "monthly_fee_rm": rm(r["monthly_fee"]), "paid_until": r["paid_until"] or "-",
            "overdue": r["overdue"], "shops": f"{len(r['outlets'])}/{r['max_outlets'] or 'no limit'}",
            "outlets": [f"{o['name']} ({o['code']})" for o in r["outlets"]], "owner_emails": [u["email"] for u in r["owners"]],
            "phone": r["phone"], "sales_30_days_rm": rm(r["sales_30d"]), "bills_30_days": r["bills_30d"],
            "last_order": r["last_order"] or "never", "client_since": r["since"], "note": r["note"]}


CLIENT = {"type": "string", "description": "Client name, part of it, one of its outlet codes, or the owner's e-mail"}


@tool("list_clients", "Owner console: every restaurant client using MejaPOS with status, plan, fee, paid-until, shops, "
      "sales of the last 30 days and last order. Also totals: active, paused, overdue, monthly income.", S({}))
async def t_clients(api: Api, a: dict):
    d = await api.call("GET", "/api/console/clients")
    return {"clients": [_client_view(r) for r in d["clients"] if not r["mine"]], "active": d["active"], "paused": d["paused"],
            "overdue": d["overdue"], "monthly_income_rm": rm(d["monthly_income"]), "clients_sales_30_days_rm": rm(d["sales_30d"]),
            "self_signup_open": d["signup_open"]}


@tool("update_client", "Owner console: change a client's plan name, monthly fee (RM), paid-until date, shops allowed, phone or note.",
      S({"client": CLIENT, "plan": {"type": "string"}, "monthly_fee_rm": {"type": "number"}, "paid_until": {"type": "string", "description": "2027-01-31"},
         "max_shops": {"type": ["integer", "null"], "description": "null = no limit"}, "phone": {"type": "string"}, "note": {"type": "string"}},
        ["client"]), write=True)
async def t_update_client(api: Api, a: dict):
    r = await _find_client(api, a["client"])
    body = {k: a[k] for k in ("plan", "paid_until", "phone", "note") if k in a}
    if "monthly_fee_rm" in a:
        body["monthly_fee"] = a["monthly_fee_rm"]
    if "max_shops" in a:
        body["max_outlets"] = a["max_shops"]
    if not body:
        raise ToolError("Nothing to change")
    return _client_view(await api.call("PUT", f"/api/console/clients/{r['id']}", body=body))


@tool("pause_client", "Owner console: pause a client (e.g. not paid). Their tills, dashboard, QR and voice orders stop with "
      "'contact your MejaPOS supplier'. Nothing is deleted.", S({"client": CLIENT}, ["client"]), write=True)
async def t_pause(api: Api, a: dict):
    r = await _find_client(api, a["client"])
    return _client_view(await api.call("POST", f"/api/console/clients/{r['id']}/pause"))


@tool("resume_client", "Owner console: switch a paused client on again.", S({"client": CLIENT}, ["client"]), write=True)
async def t_resume(api: Api, a: dict):
    r = await _find_client(api, a["client"])
    return _client_view(await api.call("POST", f"/api/console/clients/{r['id']}/resume"))


@tool("client_paid", "Owner console: record that a client paid; moves their paid-until date forward by the months paid.",
      S({"client": CLIENT, "months": {"type": "integer", "description": "Default 1"}}, ["client"]), write=True)
async def t_paid(api: Api, a: dict):
    r = await _find_client(api, a["client"])
    return _client_view(await api.call("POST", f"/api/console/clients/{r['id']}/paid", body={"months": int(a.get("months") or 1)}))


# ------------------------------------------------------------ the MCP endpoint (JSON-RPC over HTTP POST)

def _key(token: str) -> tuple[bool, bool]:
    """(key is good, key belongs to the MejaPOS owner)"""
    with SessionLocal() as db:
        row = db.scalar(select(m.AuthToken).where(m.AuthToken.token_hash == sha(token)))
        if not (row and row.kind == KEY_KIND and row.expires_at > now()):
            return False, False
        return True, is_platform_owner(db, db.get(m.User, row.user_id))


def _err(id_, code: int, msg: str) -> dict:
    return {"jsonrpc": "2.0", "id": id_, "error": {"code": code, "message": msg}}


async def _handle(msg: dict, api: Api) -> dict | None:
    if not isinstance(msg, dict) or msg.get("jsonrpc") != "2.0" or not isinstance(msg.get("method"), str):
        return _err(msg.get("id") if isinstance(msg, dict) else None, -32600, "Invalid request")
    method, id_, params = msg["method"], msg.get("id"), msg.get("params") or {}
    if "id" not in msg:              # a notification: nothing to answer
        return None
    if method == "initialize":
        asked = params.get("protocolVersion")
        return {"jsonrpc": "2.0", "id": id_, "result": {
            "protocolVersion": asked if asked in PROTOCOLS else PROTOCOLS[0],
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": "mejapos", "title": "MejaPOS", "version": VERSION},
            "instructions": INSTRUCTIONS}}
    if method == "ping":
        return {"jsonrpc": "2.0", "id": id_, "result": {}}
    if method == "tools/list":
        return {"jsonrpc": "2.0", "id": id_, "result": {"tools": [t["def"] for n, t in TOOLS.items() if api.owner or n not in OWNER_TOOLS]}}
    if method == "tools/call":
        t = TOOLS.get(params.get("name"))
        if not t or (params.get("name") in OWNER_TOOLS and not api.owner):
            return _err(id_, -32602, f"Unknown tool: {params.get('name')}")
        args = params.get("arguments") or {}
        try:
            out = await t["fn"](api, args if isinstance(args, dict) else {})
            text, bad = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, indent=1), False
        except ToolError as e:
            text, bad = str(e), True
        except (KeyError, TypeError, ValueError) as e:
            text, bad = f"Bad input: {e}", True
        return {"jsonrpc": "2.0", "id": id_, "result": {"content": [{"type": "text", "text": text}], "isError": bad}}
    if method in ("resources/list", "prompts/list"):
        return {"jsonrpc": "2.0", "id": id_, "result": {method.split("/")[0]: []}}
    return _err(id_, -32601, f"Method not found: {method}")


@router.post("/mcp")
async def mcp(request: Request):
    auth = request.headers.get("authorization", "")
    return await _serve(request, auth[7:].strip() if auth.lower().startswith("bearer ") else "")


@router.post("/mcp/{key}")
async def mcp_link(key: str, request: Request):
    """The connector link for claude.ai (phone, web, Claude Code in the cloud): its form takes a link, not a header."""
    return await _serve(request, key)


async def _serve(request: Request, token: str):
    good, is_owner = _key(token) if token else (False, False)
    if not good:
        return JSONResponse({"error": "Use a Claude key from the MejaPOS dashboard (Settings > Connect Claude)"}, 401)
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(_err(None, -32700, "Parse error"), 400)
    api = Api(token, is_owner)
    if isinstance(body, list):
        out = [r for r in [await _handle(x, api) for x in body] if r]
        return JSONResponse(out) if out else Response(status_code=202)
    res = await _handle(body, api)
    return JSONResponse(res) if res else Response(status_code=202)


@router.get("/mcp")
@router.delete("/mcp")
@router.get("/mcp/{key}")
@router.delete("/mcp/{key}")
def mcp_other():
    return Response(status_code=405, headers={"Allow": "POST"})


# ------------------------------------------------------------ Claude keys (dashboard: Settings > Connect Claude)

def _owner(request: Request, c: Ctx, db: Session) -> m.User:
    auth = request.headers.get("authorization", "")
    row = db.scalar(select(m.AuthToken).where(m.AuthToken.token_hash == sha(auth[7:].strip())))
    if not c.user or not row or row.kind != "user":
        raise HTTPException(403, "Only the owner, signed in to the dashboard, can manage Claude keys")
    return c.user


def _keys(db: Session, user: m.User):
    return db.scalars(select(m.AuthToken).where(m.AuthToken.kind == KEY_KIND, m.AuthToken.user_id == user.id,
                                                m.AuthToken.expires_at > now()).order_by(m.AuthToken.id))


@router.get("/api/claude-keys")
def claude_keys(request: Request, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    user = _owner(request, c, db)
    return [{"id": k.id, "made": printing.fmt_dt(c.outlet, k.created_at), "until": printing.fmt_dt(c.outlet, k.expires_at)}
            for k in _keys(db, user)]


@router.post("/api/claude-keys")
def claude_key_new(request: Request, body: dict = Body(default={}), c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    user = _owner(request, c, db)
    if len(list(_keys(db, user))) >= 5:
        raise HTTPException(409, "You already have 5 Claude keys. Remove an old one first.")
    days = body.get("days") if isinstance(body, dict) else None
    days = days if isinstance(days, int) and 1 <= days <= 730 else 365
    key = issue_token(db, KEY_KIND, user_id=user.id, hours=24 * days)
    db.commit()
    url = str(request.base_url).rstrip("/").replace("http://", "https://") + "/mcp"
    if "localhost" in url or "127.0.0.1" in url or "testserver" in url:
        url = url.replace("https://", "http://")
    return {"key": key, "url": url, "days": days, "link": f"{url}/{key}",
            "command": f'claude mcp add --transport http mejapos {url} --header "Authorization: Bearer {key}"'}


@router.delete("/api/claude-keys/{kid}")
def claude_key_remove(kid: int, request: Request, c: Ctx = Depends(ctx), db: Session = Depends(get_db)):
    user = _owner(request, c, db)
    row = db.scalar(select(m.AuthToken).where(m.AuthToken.id == kid, m.AuthToken.kind == KEY_KIND, m.AuthToken.user_id == user.id))
    if not row:
        raise HTTPException(404, "Key not found")
    db.delete(row)
    db.commit()
    return {"ok": True}
