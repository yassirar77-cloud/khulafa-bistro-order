"""Turn what a waiter or cashier said ("teh tarik dua, roti canai satu bungkus") into bill lines.

Only the outlet's own menu (item names and their other names) is used, so it works for any restaurant.
Nothing is added by itself: the till shows what was heard and the person taps "Add to bill"."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

NUMBERS = {
    "satu": 1, "one": 1, "dua": 2, "two": 2, "tiga": 3, "three": 3, "empat": 4, "four": 4,
    "lima": 5, "five": 5, "enam": 6, "six": 6, "tujuh": 7, "seven": 7, "lapan": 8, "eight": 8,
    "sembilan": 9, "nine": 9, "sepuluh": 10, "ten": 10,
}
AWAY = {"bungkus", "tapau", "takeaway", "bawak", "bawa", "away"}       # "take away", "bawa balik"
FILLER = {"dan", "and", "lagi", "nak", "saya", "mau", "mahu", "bagi", "kasi", "please", "tolong", "yang", "with",
          "take", "balik", "pun", "ya", "ok", "okay", "air", "order"}


def words(text: str) -> list[str]:
    text = str(text or "").lower().replace("-", " ")
    return re.findall(r"[a-z0-9]+", text)


def _same(a: str, b: str) -> bool:
    if a == b:
        return True
    return len(a) >= 4 and len(b) >= 4 and SequenceMatcher(None, a, b).ratio() >= 0.8


def _names(items) -> list[tuple[tuple[str, ...], object]]:
    out = []
    for it in items:
        for n in [it.name] + [a for a in (it.aliases or "").split(",") if a.strip()]:
            w = tuple(words(n))
            if w:
                out.append((w, it))
    out.sort(key=lambda x: -len(x[0]))                  # longest name first: "teh tarik ais" before "teh tarik"
    return out


def hear(text: str, items) -> dict:
    toks = words(text)
    names = _names([i for i in items if i.active])
    # 1. tag every word: a menu item (longest match), a number, "bungkus", or something else
    seq: list[list] = []
    i = 0
    while i < len(toks):
        hit = None
        for w, it in names:
            n = len(w)
            span = toks[i:i + n]
            in_order = len(span) == n and all(_same(span[k], w[k]) for k in range(n))
            # "teh o ais limau" for Teh O Limau Ais: the same words in another order
            any_order = n > 1 and not in_order and len(span) == n and sorted(span) == sorted(w)
            if in_order or any_order:
                exact = tuple(span) == w
                if not hit or n > hit[0] or (n == hit[0] and exact and not hit[2]):
                    hit = (n, it, exact)
            elif hit and n < hit[0]:
                break
        if hit:
            seq.append(["item", hit[1], tuple(toks[i:i + hit[0]])])
            i += hit[0]
            continue
        t = toks[i]
        if t.isdigit() and 0 < int(t) < 100:
            seq.append(["num", int(t)])
        elif t in NUMBERS:
            seq.append(["num", NUMBERS[t]])
        elif t in AWAY:
            seq.append(["away"])
        elif t not in FILLER:
            seq.append(["other", t])
        i += 1

    # 2. give each number and "bungkus" to its item. A number right after an item is that item's
    #    count ("teh tarik dua") unless that item already had its count in front ("dua teh tarik satu roti")
    lines: list[dict] = []
    unknown: list[str] = []
    pending_qty = None
    pending_away = False
    last = None
    for k, s in enumerate(seq):
        if s[0] == "item":
            ln = {"item": s[1], "qty": None, "front": False, "away": pending_away}
            if pending_qty is not None:
                ln["qty"], ln["front"] = pending_qty, True
            pending_qty, pending_away = None, False
            lines.append(ln)
            last = ln
        elif s[0] == "num":
            nxt = seq[k + 1][0] if k + 1 < len(seq) else None
            prev = seq[k - 1][0] if k else None
            if last and last["qty"] is None and prev in ("item", "away") and not (nxt == "item" and last["front"]):
                last["qty"] = s[1]
            else:
                pending_qty = s[1]
        elif s[0] == "away":
            prev = seq[k - 1][0] if k else None
            if last and prev in ("item", "num"):
                last["away"] = True
            else:
                pending_away = True
        else:
            prev = seq[k - 1][0] if k else None
            if last and (prev in ("item", "num", "away") or (prev == "other" and last.get("note"))):
                last["note"] = (last.get("note", "") + " " + s[1]).strip()   # "teh tarik kurang manis"
            else:
                unknown.append(s[1])
    return {
        "lines": [{"item_id": ln["item"].id, "name": ln["item"].name, "qty": ln["qty"] or 1, "takeaway": ln["away"], "note": ln.get("note", ""),
                   "sold_out": bool(ln["item"].sold_out)} for ln in lines],
        "unknown": unknown,
    }
