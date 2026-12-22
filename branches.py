"""Restaurant branches. One server runs them all: each branch has its own menu and
prices (from its own myPos daily reports), its own table QR codes, and its own orders
on the cashier / kitchen / TV / manager screens. Aisha only offers what that branch sells.

Khulafa Bistro is the original branch: plain /table/T05 links and screens without a
branch chosen keep working exactly as before.
"""
from __future__ import annotations

import importlib.util
import os
import re
import sys
import threading
from pathlib import Path

ROOT = Path(__file__).parent
DEFAULT = "bistro"

BRANCHES = {
    "bistro": {"name": "Khulafa Bistro", "pos": "BISTRO7", "menu": "menu_pos.json", "tables": (1, 90)},
    "vista": {"name": "Khulafa Vista Alam", "pos": "VISTA", "menu": "menus/vista.json", "tables": (13, 37)},
    "sek6": {"name": "Restoran Hj Sharfuddin Sek 6", "pos": "SEK6", "menu": "menus/sek6.json", "tables": (17, 51)},
    "jakel": {"name": "Nasi Kandar Khulafa Sek 7", "pos": "JAKEL", "menu": "menus/jakel.json", "tables": (1, 23)},
    # Khulafa Signature, Plaza Azalea Sek 14 (myPos "SEK14"): its own prices; its tables are 25-32 and 36-71
    "signature": {"name": "Khulafa Signature", "pos": "SEK14", "menu": "menus/signature.json", "tables": (25, 71),
                  "table_ranges": ((25, 32), (36, 43), (44, 71))},
}


def ready(branch: str) -> bool:
    """A branch takes orders once its menu file is there."""
    b = BRANCHES.get(branch)
    return bool(b) and (ROOT / b["menu"]).exists()


def pick(branch) -> str:
    """The branch a request is for; anything unknown is the original branch."""
    b = str(branch or "").strip().lower()
    return b if b in BRANCHES and ready(b) else DEFAULT


def name(branch) -> str:
    return BRANCHES[pick(branch)]["name"]


def tables(branch) -> tuple:
    """(first, last) table number this branch uses: the default range on its QR print page."""
    return BRANCHES[pick(branch)]["tables"]


def table_list(branch) -> list:
    """Every table number this branch uses, in order (a shop whose tables are not one run lists its runs)."""
    b = BRANCHES[pick(branch)]
    runs = b.get("table_ranges") or (b["tables"],)
    return sorted({n for lo, hi in runs for n in range(lo, hi + 1)})


def table_runs(branch) -> str:
    """The branch's tables as people write them: "25-32, 36-71"."""
    nums, runs = table_list(branch), []
    for n in nums:
        if runs and n == runs[-1][1] + 1:
            runs[-1][1] = n
        else:
            runs.append([n, n])
    return ", ".join(f"{a}-{b}" if a != b else f"{a}" for a, b in runs)


def public_list():
    return [{"id": k, "name": v["name"], "ready": ready(k)} for k, v in BRANCHES.items()]


def chat_ids(branch) -> list:
    """Telegram chats told about a new order. The original branch keeps its settings;
    another branch only when TELEGRAM_CHAT_<BRANCH> is set (e.g. TELEGRAM_CHAT_VISTA)."""
    b = pick(branch)
    if b == DEFAULT:
        return None                     # main.py's usual cashier / owner chats
    ids = os.environ.get(f"TELEGRAM_CHAT_{b.upper()}", "")
    return [x.strip() for x in re.split(r"[,\s]+", ids) if x.strip()]


# ── Aisha per branch ─────────────────────────────────────────────────────
# Aisha's modules read the menu once, when they load. For another branch they are
# loaded a second time, as separate copies that read that branch's menu file, so one
# branch's menu can never leak into another's answer.

NASI_KANDAR = """

At this restaurant the menu names a nasi kandar plate by its main dish: "nasi kandar ayam" is "nasi ayam",
"nasi kandar ikan" is "nasi ikan" (if on the menu, else "nasi putih ikan"), "nasi kandar biasa" / "nasi kandar
kosong" is "nasi putih". "nasi kandar ayam goreng" is "nasi ayam" with the note "ayam goreng" - never "nasi goreng ayam",
which is fried rice. Use those menu names; the kuah the customer asks for ("kuah asing", "kuah campur", "banjir") is a
note on that item."""

_CHAIN = ["order_engine", "menu_validator", "hearing", "notes_guard", "brain", "waiter"]
_engines: dict = {}
_lock = threading.Lock()


class Engine:
    def __init__(self, mods):
        self.order_engine = mods["order_engine"]
        self.brain = mods["brain"]
        self.waiter = mods["waiter"]
        self.MENU = self.order_engine.MENU


def engine(branch) -> Engine:
    b = pick(branch)
    if b in _engines:
        return _engines[b]
    with _lock:
        if b not in _engines:
            if b == DEFAULT:
                import brain, order_engine, waiter    # the modules everyone already uses
                _engines[b] = Engine({"order_engine": order_engine, "brain": brain, "waiter": waiter})
            else:
                _engines[b] = Engine(_load_copies(b))
    return _engines[b]


def _load_copies(branch):
    saved = {n: sys.modules.get(n) for n in _CHAIN}
    mods = {}
    try:
        for n in _CHAIN:
            spec = importlib.util.spec_from_file_location(f"{n}__{branch}", ROOT / f"{n}.py")
            m = importlib.util.module_from_spec(spec)
            if n == "order_engine":
                m.BRANCH_MENU_FILE = BRANCHES[branch]["menu"]   # only this branch's own POS items
            sys.modules[n] = m          # the copies loaded after this one import this copy
            sys.modules[spec.name] = m
            spec.loader.exec_module(m)
            mods[n] = m
        mods["waiter"]._BOUND = {"order_engine": mods["order_engine"], "brain": mods["brain"]}
        mods["brain"].SYSTEM = mods["brain"].SYSTEM.replace("Khulafa Bistro", BRANCHES[branch]["name"]) + NASI_KANDAR
    finally:
        for n, m in saved.items():
            if m is None:
                sys.modules.pop(n, None)
            else:
                sys.modules[n] = m
    return mods
