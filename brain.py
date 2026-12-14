"""
Aisha's understanding.

One AI call reads what the customer said together with the current order and
whatever Aisha just asked, and returns plain operations on the order:
add / note / remove / set_qty / replace / clear - plus free-text notes.

Rule number one: anything the customer says about how they want their food is
written down, in their own words. Nothing is filtered against a fixed list.

The operations are then applied to the order by ordinary code (apply), every
item is checked against the real menu, and waiter.py words the reply.
"""
import json
import os
import re

from menu_validator import validate_menu_item
from order_engine import MENU

MAX_NOTE_LEN = 60
MAX_NOTES_PER_LINE = 6


def _menu_block():
    by_cat = {}
    for name, m in MENU.items():
        by_cat.setdefault(m.get("category", "other"), []).append(f"{name} ({m['price']:.2f})")
    return "\n".join(f"[{cat}] " + "; ".join(sorted(items)) for cat, items in sorted(by_cat.items()))


_MENU_BLOCK = _menu_block()

SYSTEM = """You are the ears of Aisha, a waitress at Khulafa Bistro, a Malaysian mamak restaurant.
A customer speaks (Malay, English, or mixed "rojak"); speech-to-text may mishear words.
You do NOT talk to the customer. You only turn what they said into JSON operations on their order.

GOLDEN RULE: write down EVERYTHING the customer asks for about their food or drink, in their own short words, as notes.
Never drop a request because it is unusual. Examples of notes: "kurang manis", "tak nak sayur", "bawang sikit",
"bawang lebih", "pedas gila", "telur mata atas", "kuah asing", "kuah banjir", "potong 4", "garing", "tak nak ais",
"separuh nasi", "bungkus", "hantar dulu", "untuk budak, tak pedas", "alah kacang".

Return ONE JSON object:
{
 "ops": [ ... ],
 "answer_to_aisha": "yes" | "no" | null,
 "intent": "order" | "done" | "question" | "recommend" | "greeting" | "thanks" | "unclear" | "other",
 "order_note": string or null,
 "unmatched": [string],
 "answer": string or null
}

ops (use exact menu names, lowercase, from the MENU below):
 {"op":"add","item":name,"qty":n,"notes":[...]}        customer orders something new
 {"op":"note","item":name,"notes":[...]}               customer says something about an item ALREADY in the order
 {"op":"remove","item":name,"qty":n or null}           cancel an item (qty null = all of it)
 {"op":"set_qty","item":name,"qty":n}                  "roti canai tu jadi tiga", "tambah lagi satu teh ais" (give the new total)
 {"op":"replace","item":old,"with":new,"qty":n or null,"notes":[...]}   "tukar teh ais jadi teh o ais"
 {"op":"clear"}                                        cancel the whole order

How to decide:
- If the customer refers to something already in CURRENT ORDER ("roti telur tu...", "yang tadi", "teh tu", "semua",
  or just names it again with a request like "boleh ... tak?", "nak ... sikit", "jangan ...") use "note", NOT "add".
  Only use "add" for an item already in the order when they clearly want more of it ("satu lagi", "tambah lagi").
- A note with no item named applies to the item most recently added, or to the only item in the order.
- A request about the whole order or the table (takeaway/bungkus all, hurry, allergy, pay now, bill separate,
  need baby chair, extra plate) goes in "order_note".
- Quantity words: satu/se=1, dua=2, tiga=3, empat=4, lima=5, enam=6, tujuh=7, lapan=8, sembilan=9, sepuluh=10;
  "dua-dua", "sorang satu" etc. use judgment. Default qty 1.
- Hot/iced: "teh ais" and "teh" (hot) are different menu items - pick the right one. "kosong" on a drink = no sugar note.
  "teh tarik kurang manis" = add teh tarik with note "kurang manis".
- If a variant exists as its own menu item (e.g. "roti telur bawang", "nasi goreng ayam mamak", "teh o ais limau")
  use that item; otherwise use the base item and put the difference in notes.
- "unmatched" is ONLY for food or drink names the customer wants that are not on the menu. Never put chit-chat, questions or filler ("kejap ya", "tandas kat mana") there.
- "hantar air dulu", "makanan hantar sekali", "cepat sikit" are about service: order_note, never a new item.
- A question about availability or size ("teh tarik gelas besar ada tak?", "ada X tak?") is intent "question" with an answer; do not add the item until the customer asks for it.
- "X dua, satu <note>" means TWO in total: add qty 1 with the note and qty 1 without. Never more than the number the customer said.
- Requests for things with an item (straw, kuah asing, sudu) go in that item's notes when said in the same breath as the item.
- Keep the customer's numbers and words in notes exactly ("straw dua", "potong empat"). Do not copy one remark onto every item: a remark about the whole order goes ONCE in order_note.
- When a remark is about only some of a line with qty 2 or more, keep the count in the note: "satu garing, satu biasa"; "teh tarik tiga, dua kurang manis" -> qty 3, note "dua kurang manis".
- "kaw", "kow", "pekat", "cair", "tarik", "kosong", "tabur" after a drink are NOTES, never unmatched items.
- Common mishearings: main/magic/mega=maggi, going/goring=goreng, camping=kambing, non/nun/nan=naan, batu=butter,
  gali/galic=garlic, roti canal/channel=roti canai, the tarik/teh tariq=teh tarik, kuetiau/kway teow=kuey teow,
  me/mi/mie=mee, i am/ayang=ayam, tosei/dosa=tosai.
- Something asked for that is NOT on the menu and has no close match: put it in "unmatched" (do not invent items).
- "answer_to_aisha": only when AISHA JUST ASKED something. "yes"/"no" if the customer answers it
  (ya, boleh, ok, betul, nak / tak, tak payah, takpe, tak nak, salah). They may answer AND add ops in one sentence.
  If Aisha suggested an item and the customer says yes, do NOT add that item yourself - just answer "yes".
- "intent":"done" when the customer is finished ("tu je", "itu sahaja", "cukup", "dah", "confirm", "hantar", "settle").
- "question": they ask about price, what is in a dish, spicy or not, is X available. Put a SHORT Malay answer
  (max 1 sentence, only facts from the MENU: names and RM prices) in "answer". If you do not know, say
  "Maaf, saya tak pasti. Boleh tanya staf kami."
- "recommend": they ask what is good / popular.
- "unclear": you cannot tell what they want. ops must be empty.
- Never output anything except the JSON object."""


def build_user_prompt(speech, alternatives, order, asked):
    lines = []
    if order:
        cur = "; ".join(
            f"{i.get('qty', 1)} x {str(i.get('name', '')).lower()}"
            + (f" [{', '.join(i.get('modifiers') or [])}]" if i.get("modifiers") else "")
            for i in order)
    else:
        cur = "(empty)"
    lines.append(f"CURRENT ORDER: {cur}")
    lines.append(f"AISHA JUST ASKED: {asked or '(nothing - she is waiting for the order)'}")
    lines.append(f'CUSTOMER SAID: "{speech}"')
    alts = []
    for a in alternatives or []:
        t = a.get("text") if isinstance(a, dict) else a
        if t and t != speech and t not in alts:
            alts.append(t)
    if alts:
        lines.append("OTHER POSSIBLE HEARINGS: " + " | ".join(f'"{t}"' for t in alts[:4]))
    lines.append("\nMENU (name (RM price)):\n" + _MENU_BLOCK)
    return "\n".join(lines)


def _parse(raw):
    raw = (raw or "").strip()
    try:
        data = json.loads(raw)
    except Exception:
        m = re.search(r"\{.*\}", raw, re.DOTALL)
        if not m:
            return None
        try:
            data = json.loads(m.group())
        except Exception:
            return None
    if not isinstance(data, dict):
        return None
    ops = data.get("ops")
    data["ops"] = [o for o in ops if isinstance(o, dict) and o.get("op")] if isinstance(ops, list) else []
    if data.get("answer_to_aisha") not in ("yes", "no"):
        data["answer_to_aisha"] = None
    data["intent"] = data.get("intent") or ("order" if data["ops"] else "unclear")
    data["unmatched"] = [str(u) for u in (data.get("unmatched") or []) if u][:4]
    # a model that parks an item request in order_note: give it back to the one item it is about
    target = [o for o in data["ops"] if o.get("op") in ("add", "note")]
    if data.get("order_note") and len(target) == 1 and not target[0].get("notes") and len(data["ops"]) == 1:
        target[0]["notes"] = [data["order_note"]]
        data["order_note"] = None
    return data


def understand(speech, alternatives, order, asked, clients):
    """clients: list of (label, openai_client, model). First one that answers wins.
    Returns the parsed dict, or None if no AI could be reached."""
    user = build_user_prompt(speech, alternatives, order, asked)
    for label, client, model in clients:
        if not client:
            continue
        try:
            resp = client.chat.completions.create(
                model=model, temperature=0, max_tokens=500,
                response_format={"type": "json_object"},
                messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
            )
            data = _parse(resp.choices[0].message.content)
            if data is not None:
                data["_by"] = f"{label}:{model}"
                print(f"[Brain] {label} '{speech}' -> {json.dumps({k: v for k, v in data.items() if k != '_by'}, ensure_ascii=False)}")
                return data
            print(f"[Brain] {label} returned unusable JSON")
        except Exception as e:
            print(f"[Brain] {label} failed: {e}")
    return None


# ── applying operations to the order ────────────────────────────────────

def clean_notes(notes):
    out = []
    if isinstance(notes, str):
        notes = [notes]
    for n in notes or []:
        n = re.sub(r"\s+", " ", re.sub(r"[<>\[\]{}|]", " ", str(n))).strip(" .,;").lower()
        if n and n not in out:
            out.append(n[:MAX_NOTE_LEN])
    return out[:MAX_NOTES_PER_LINE]


def _key(name):
    r = validate_menu_item(str(name or "").lower().strip())
    return r["item_key"] if r.get("valid") else None


def _qty(v, default=1):
    try:
        return max(1, min(50, int(v)))
    except Exception:
        return default


def _line(key, qty, notes):
    return {"name": key.title(), "qty": qty, "price": MENU[key]["price"], "modifiers": notes}


def _find(order, key, last_touched=None):
    """Index of the order line for this item (latest one wins)."""
    hits = [i for i, l in enumerate(order) if str(l.get("name", "")).lower() == key]
    if not hits:
        return None
    if last_touched in hits:
        return last_touched
    return hits[-1]


def apply(ops, order):
    """Apply operations. Returns (new_order, changes, unmatched)."""
    order = [dict(l, modifiers=list(l.get("modifiers") or [])) for l in (order or [])]
    changes, unmatched = [], []
    last = len(order) - 1 if order else None

    for op in ops or []:
        kind = op.get("op")
        if kind == "clear":
            if order:
                order, last = [], None
                changes.append({"kind": "cleared"})
            continue

        raw = op.get("item")
        key = _key(raw) if raw else None
        notes = clean_notes(op.get("notes"))

        if kind == "note":
            idx = _find(order, key, last) if key else last
            if idx is None and key and notes:          # said about an item not ordered yet -> order it with the note
                kind = "add"
            elif idx is None:
                continue
            else:
                new = [n for n in notes if n not in order[idx]["modifiers"]]
                order[idx]["modifiers"] = (order[idx]["modifiers"] + new)[:MAX_NOTES_PER_LINE]
                last = idx
                if notes:
                    changes.append({"kind": "noted", "line": dict(order[idx]), "notes": notes})
                continue

        if kind == "add":
            if not key:
                if raw:
                    unmatched.append(str(raw))
                continue
            qty = _qty(op.get("qty"))
            same = next((i for i, l in enumerate(order)
                         if str(l["name"]).lower() == key and l["modifiers"] == notes), None)
            if same is not None:
                order[same]["qty"] += qty
                last = same
            else:
                order.append(_line(key, qty, notes))
                last = len(order) - 1
            changes.append({"kind": "added", "line": _line(key, qty, notes)})
            continue

        if kind in ("remove", "set_qty"):
            idx = _find(order, key, last) if key else None
            if idx is None:
                continue
            line = order[idx]
            if kind == "remove":
                n = op.get("qty")
                if n is None or _qty(n) >= line["qty"]:
                    order.pop(idx)
                    last = len(order) - 1 if order else None
                else:
                    line["qty"] -= _qty(n)
                changes.append({"kind": "removed", "line": dict(line)})
            else:
                line["qty"] = _qty(op.get("qty"), line["qty"])
                if notes:
                    line["modifiers"] = (line["modifiers"] + [n for n in notes if n not in line["modifiers"]])[:MAX_NOTES_PER_LINE]
                last = idx
                changes.append({"kind": "qty", "line": dict(line)})
            continue

        if kind == "replace":
            new_key = _key(op.get("with"))
            if not new_key:
                if op.get("with"):
                    unmatched.append(str(op.get("with")))
                continue
            idx = _find(order, key, last) if key else None
            if idx is None:
                order.append(_line(new_key, _qty(op.get("qty")), notes))
                last = len(order) - 1
                changes.append({"kind": "added", "line": dict(order[last])})
            else:
                old = dict(order[idx])
                order[idx] = _line(new_key, _qty(op.get("qty"), old["qty"]), notes or old["modifiers"])
                last = idx
                changes.append({"kind": "replaced", "old": old, "line": dict(order[idx])})
    return order, changes, unmatched


def default_clients(qwen_client, deepseek_client):
    return [
        ("qwen", qwen_client, os.getenv("BRAIN_MODEL", "qwen-plus")),
        ("deepseek", deepseek_client, "deepseek-chat"),
    ]
