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
import time
from difflib import SequenceMatcher
from functools import lru_cache

import hearing
import notes_guard
from menu_validator import validate_menu_item
from order_engine import MENU

DEFAULT_MODELS = "qwen-plus,qwen-flash"
MAX_NOTE_LEN = 60
MAX_NOTES_PER_LINE = 6


def _menu_block():
    by_cat = {}
    for name, m in MENU.items():
        by_cat.setdefault(m.get("category", "other"), []).append(f"{name} ({m['price']:.2f})")
    return "\n".join(f"[{cat}] " + "; ".join(sorted(items)) for cat, items in sorted(by_cat.items()))


_MENU_BLOCK = _menu_block()

SYSTEM = """You are the ears of Aisha, a waitress at Khulafa Bistro, a Malaysian mamak restaurant.
The customer speaks Malay, English or a mix ("rojak"). Their words reach you through a phone's speech-to-text,
which often writes a menu word as a different word that SOUNDS the same.
You never talk to the customer. You only turn what they said into JSON operations on their order.

THREE RULES, IN THIS ORDER
1. ITEMS FIRST. Find every food or drink the customer is ordering. Things joined by "dengan", "sama", "dan", "and",
   "with", "pastu", "lepas tu", "tambah", a comma or a pause are normally SEPARATE items
   ("sirap bandung dengan limau panas" = two drinks). A phrase that names a food or a drink is an ITEM, never a note.
2. THEN NOTES. Everything the customer says about HOW they want an item - taste, cooking, what to leave out, what to
   add, how to serve - is written as a short note on THAT item, in the customer's own words. A note belongs to the item
   it was said next to (normally the item named just before it). Never drop a request because it is unusual.
   Examples of notes: "kurang manis", "tak nak sayur", "bawang sikit", "pedas gila", "telur mata atas", "kuah asing",
   "kuah banjir", "potong 4", "garing", "tak nak ais", "tak nak biji", "separuh nasi", "bungkus", "untuk budak, tak pedas".
3. NEVER HIDE A GUESS IN A NOTE. A note must make sense as an instruction for that item. If a phrase is not an
   instruction, ask yourself which menu item it SOUNDS like; if one fits, it is that item. A food or drink that is
   really not on the menu goes in "unmatched" - never in a note, never as an invented item.

MISHEARD WORDS
- The input may list SOUND-ALIKE phrases: parts of the transcript that sound like a menu item. Trust them unless the
  sentence clearly means something else.
- "lima" can be the number 5 or a misheard LIMAU (lime). It is LIMAU when it sits right before ais/panas/suam
  ("lima ais" = limau ais, "teh o lima ais" = teh o limau ais, "sirap lima ais" = sirap limau ais). It is the NUMBER 5
  when it comes before an item ("lima teh ais" = 5 teh ais) or after a complete item name ("teh ais lima" = 5 teh ais,
  "roti canai lima" = 5 roti canai). If the input has a line starting "LIMA:", follow it.
- "teh si", "kopi si", "nescafe si" = teh c, kopi c, nescafe c (the C is evaporated milk).
- Usual mishearings: the/tea/tek/ter = teh, tertarik = teh tarik, copy = kopi, ice/eyes = ais, bali/barley = barli,
  main/magic/mega/megi = maggi, going/goring = goreng, me/mi/mie = mee, mihun/mee hoon = bihun,
  kuetiau/kuiter/kway teow/koay teow = kuey teow, bahasa/basa = basah, canal/channel/chanai = canai, non/nun/nan = naan,
  tose/tosei/dosa/thosai = tosai, chapati/capati = capati, camping = kambing, batu = butter, galic = garlic,
  nasik = nasi, beriani/biryani = briyani, martabak = murtabak, indomie = indomee, i am/ayang = ayam.
- At the very start of a sentence "china", "cina", "senarai", "sana" are usually a misheard "saya nak": ignore them.
- Once a misheard word has been used to pick the item ("bahasa" -> basah), do not also write it as a note.
- If OTHER POSSIBLE HEARINGS are given, use them to settle unclear words.

Return ONE JSON object and nothing else:
{
 "ops": [ ... ],
 "answer_to_aisha": "yes" | "no" | null,
 "intent": "order" | "done" | "question" | "recommend" | "greeting" | "thanks" | "unclear" | "other",
 "order_note": string or null,
 "unmatched": [string],
 "answer": string or null
}

ops (item names exactly as in the MENU, lowercase):
 {"op":"add","item":name,"qty":n,"notes":[...]}        the customer orders something new
 {"op":"note","item":name,"notes":[...]}               the customer says something about an item ALREADY in the order
 {"op":"remove","item":name,"qty":n or null}           cancel an item (qty null = all of it)
 {"op":"set_qty","item":name,"qty":n}                  "roti canai tu jadi tiga", "tambah lagi satu teh ais" (give the new total)
 {"op":"replace","item":old,"with":new,"qty":n or null,"notes":[...]}   "tukar teh ais jadi teh o ais"
 {"op":"clear"}                                        cancel the whole order

How to decide:
- "add" qty is how many MORE to add (default 1). Only "set_qty" takes the new total.
  "roti canai satu lagi tapi yang ni garing" -> add roti canai qty 1 notes ["garing"].
- A short name that is part of an item already in the order, said with a remark and no number ("roti bawang nak
  bawang sikit" when the order has roti telur bawang; "nasi goreng tu..." when it has nasi goreng kampung) is about
  THAT item: use "note".
- ONLY when the customer asks to MAKE an ordered drink iced or hot ("teh tarik tu buat ais", "tukar jadi panas"):
  "replace" it with the iced/hot menu item when one exists (teh tarik -> teh ais), otherwise note "ais" / "panas".
  Remarks about ice or sugar ("tak nak ais banyak", "ais sikit", "kurang manis") are notes - the item stays.
- If the customer refers to something already in CURRENT ORDER ("roti telur tu...", "yang tadi", "teh tu", "semua",
  or just names it again with a request like "boleh ... tak?", "nak ... sikit", "jangan ...") use "note", NOT "add".
  Only use "add" for an item already in the order when they clearly want more of it ("satu lagi", "tambah lagi").
- A note with no item named applies to the item most recently added, or to the only item in the order.
- A request about the whole order or the table (takeaway/bungkus all, hurry, allergy, pay now, bill separate,
  baby chair, extra plate, spoons, tissue) goes ONCE in "order_note", not on every item.
  "hantar air dulu", "makanan hantar sekali", "cepat sikit" are about service: order_note, never a new item.
- Quantity words: satu/se-=1, dua=2, tiga=3, empat=4, lima=5, enam=6, tujuh=7, lapan=8, sembilan=9, sepuluh=10.
  Default qty 1. Never more than the number the customer said.
- "X dua, satu <note>" means TWO in total: qty 1 with the note and qty 1 without. With three or more, keep one line
  and keep the count in the note: "teh tarik tiga, dua kurang manis" -> qty 3, note "dua kurang manis".
- Hot and iced are different menu items: "teh ais" / "teh", "milo ais" / "milo panas". Pick the one that was said.
- If a variant exists as its own menu item ("roti telur bawang", "nasi goreng ayam mamak", "teh o limau ais")
  use that item; otherwise use the base item and put the difference in notes.
- "kaw", "pekat", "cair", "kosong", "tarik", "tabur" after a drink are notes ("kosong" = no sugar).
- Keep the customer's numbers and words in notes exactly ("straw dua", "potong empat").
- A question ("ada X tak?", "berapa harga X?", "X pedas tak?", "X tu besar ke?") is intent "question" with an
  answer and NO ops: asking about an item is not ordering it. Add only if they also order ("...bagi satu").
- "unmatched" is ONLY for food or drink the customer wants that is not on the menu. Never chit-chat or filler.
- People talking to each other, thinking aloud, or noise ("kejap ya", "kau nak apa", "testing") change nothing:
  ops empty, intent "other".
- "answer_to_aisha": only when AISHA JUST ASKED something. "yes"/"no" if the customer answers it
  (ya, boleh, ok, betul, nak / tak, tak payah, takpe, tak nak, salah). They may answer AND add ops in one sentence.
  If Aisha suggested an item and the customer says yes, do NOT add that item yourself - just answer "yes".
- "intent":"done" when the customer is finished ("tu je", "itu sahaja", "cukup", "dah", "confirm", "hantar").
- "question": put a SHORT Malay answer (one sentence, only facts from the MENU: names and RM prices) in "answer".
  If you do not know, answer "Maaf, saya tak pasti. Boleh tanya staf kami."
- "recommend": they ask what is good or popular.
- "unclear": you cannot tell what they want. ops must be empty.

EXAMPLES (only "ops" shown)
order empty | "sirap bandung ais sama lima panas kurang manis"
 -> [{"op":"add","item":"sirap bandung ais","qty":1,"notes":[]},{"op":"add","item":"limau panas","qty":1,"notes":["kurang manis"]}]
order empty | "nasi goreng kampung tak nak pedas dengan teh ais dua kurang manis"
 -> [{"op":"add","item":"nasi goreng kampung","qty":1,"notes":["tak nak pedas"]},{"op":"add","item":"teh ais","qty":2,"notes":["kurang manis"]}]
order: 1 x roti canai; 1 x roti telur bawang | "roti telur tu boleh bawang sikit tak"
 -> [{"op":"note","item":"roti telur bawang","notes":["bawang sikit"]}]
order empty | "me goreng mamak satu dengan ayam masak lemak"
 -> [{"op":"add","item":"mee goreng mamak","qty":1,"notes":[]}]   and "unmatched":["ayam masak lemak"]
order: 2 x teh ais | "eh satu je, lagi satu tukar milo ais"
 -> [{"op":"set_qty","item":"teh ais","qty":1},{"op":"add","item":"milo ais","qty":1,"notes":[]}]

MENU (name (RM price)):
""" + _MENU_BLOCK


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
    heard = hearing.hints(speech)
    if heard:
        lines.append("SOUND-ALIKE: " + "; ".join(f'"{h}" sounds like the menu item "{m}"' for h, m in heard))
    lima = hearing.lima_reading(speech)
    if lima == "number":
        lines.append('LIMA: here "lima" is the number 5 (a quantity), not limau.')
    elif lima == "limau":
        lines.append('LIMA: here "lima" is a misheard "limau" (lime), not a number.')
    elif lima == "both":
        lines.append('LIMA: the "lima" inside the SOUND-ALIKE phrase is limau (lime); the other "lima" is the number 5.')
    return "\n".join(lines)


# words that show a remark is about the whole order or the table, not one item
_WHOLE_ORDER = re.compile(r"semua|bungkus|tapau|take ?away|cepat|hantar|bil|bayar|alah|alerg|allerg|kerusi|pinggan|"
                          r"sudu|garpu|tisu|tissue|meja|dulu|sekali|anak|baby|budak|orang")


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
    note = str(data.get("order_note") or "")
    if note and len(target) == 1 and len(data["ops"]) == 1 and not _WHOLE_ORDER.search(note.lower()):
        target[0]["notes"] = list(target[0].get("notes") or []) + [note]
        data["order_note"] = None
    return data


def repair(data, speech):
    """Safety net: a 'note' that sounds like a menu item ("lima ais") is an item, never a note.
    Notes said after it in the sentence go with the new item."""
    said = " ".join(hearing.words(speech))
    where = lambda text: said.find(" ".join(hearing.words(text)))
    fixed, out = [], []
    for op in data.get("ops", []):
        out.append(op)
        if op.get("op") not in ("add", "note", "set_qty", "replace") or not op.get("notes"):
            continue
        notes = clean_notes(op["notes"])
        own = op.get("with") if op.get("op") == "replace" else op.get("item")
        for n in list(notes):
            if n not in notes:
                continue
            name = hearing.item_like(n, own)
            if not name:
                continue
            at = where(n)
            follow = [o for o in notes if o != n and at >= 0 and where(o) > at and not hearing.item_like(o, own)]
            notes = [o for o in notes if o != n and o not in follow]
            out.append({"op": "add", "item": name, "qty": 1, "notes": follow})
            fixed.append((n, name))
        op["notes"] = notes
    data["ops"] = out
    if data.get("order_note"):
        name = hearing.item_like(data["order_note"])
        if name:
            out.append({"op": "add", "item": name, "qty": 1, "notes": []})
            fixed.append((data["order_note"], name))
            data["order_note"] = None
    if fixed:
        print(f"[Brain] repaired item-like notes: {fixed}")
        if data.get("intent") in ("unclear", "other", None):
            data["intent"] = "order"
    return data


def no_stand_ins(data, speech, alternatives=None):
    """"ikan bakar satu" when the menu has no ikan bakar: the AI may report it as not on the menu AND
    add "ikan goreng" in its place ("nasi ayam penyet" -> "nasi ayam"). A dish the customer did not
    name is never added as a stand-in: an added item that shares a word with an unmatched dish, and
    was not said anywhere outside that dish's own words, is dropped."""
    unmatched = [hearing.words(str(u)) for u in data.get("unmatched") or []]
    if not unmatched:
        return data

    def outside_unmatched(text):
        """The words of the sentence that are not part of the unmatched dishes themselves."""
        toks = hearing.words(text)
        for u in unmatched:
            for i in range(len(toks) - len(u) + 1):
                if u and toks[i:i + len(u)] == u:
                    toks = toks[:i] + toks[i + len(u):]
                    break
        return set(toks) | set(hearing.as_menu_words(toks))

    heard = outside_unmatched(speech)
    for a in alternatives or []:
        heard |= outside_unmatched(str((a.get("text") if isinstance(a, dict) else a) or ""))
    hinted = {name for _, name in hearing.hints(speech)}
    keep = []
    for o in data.get("ops") or []:
        name = str(o.get("item") or "").lower()
        if o.get("op") == "add" and name and name not in hinted:
            words = name.split()
            unsaid = [w for w in words if w not in heard]
            if unsaid and any(set(words) & set(u) for u in unmatched):
                print(f"[Brain] '{name}' was not asked for (stand-in for {data['unmatched']}): dropped")
                continue
        keep.append(o)
    data["ops"] = keep
    return data


def exact_names_win(data, speech, alternatives=None):
    """The transcript says "teh c ais" word for word but the AI wrote "kopi c ais": the customer's
    words win. Only when the AI's item was not said, and an item that WAS said word for word is
    missing from the result and differs from the AI's item by one word."""
    said = hearing.said_items(speech)
    if not said:
        return data
    heard = set(hearing.words(speech)) | set(hearing.as_menu_words(hearing.words(speech)))
    for a in alternatives or []:
        t = a.get("text") if isinstance(a, dict) else a
        heard |= set(hearing.words(str(t or "")))
        heard |= set(hearing.as_menu_words(hearing.words(str(t or ""))))
    hinted = {name for _, name in hearing.hints(speech)}
    ops = data.get("ops") or []
    field = lambda o: "with" if o.get("op") == "replace" else "item"
    chosen = {_key(o.get(field(o))) for o in ops if o.get("op") in ("add", "replace")}
    chosen |= {_key(o.get("item")) for o in ops}
    missing = [y for y in said if y not in chosen and len(y.split()) >= 2]
    for o in ops:
        if o.get("op") not in ("add", "replace") or not missing:
            continue
        x = _key(o.get(field(o)))
        if not x or x in said or x in hinted:
            continue                                  # the AI's item was said (or sounds like what was said)
        xs = set(x.split())
        others = {w for z in chosen if z and z != x for w in z.split()}
        for y in missing:
            ys = set(y.split())
            dropped_a_word = xs < ys and not ((ys - xs) & others)     # "kopi o ais" written as "kopi ais"
            swapped_a_word = (not xs <= heard and len(xs) == len(ys)  # "teh c ais" written as "kopi c ais"
                              and len(xs & ys) == len(xs) - 1)
            # "kopi o panas" written as "kopi panas" (with milk): "kopi o" was said, then how they want it
            temp_took_a_word = (len(xs - ys) == 1 and len(ys - xs) == 1 and (xs - ys) <= {"panas", "suam"}
                                and (xs - ys) <= heard and not ((ys - xs) & others))
            if dropped_a_word or swapped_a_word or temp_took_a_word:
                print(f"[Brain] AI wrote '{x}' but the customer said '{y}': using '{y}'")
                o[field(o)] = y
                missing.remove(y)
                break
    return data


def _heard_words(speech, alternatives=None):
    """Every word the phone heard: the sentence, its other possible hearings, and the menu's spelling of them."""
    heard = set()
    for text in [speech] + [(a.get("text") if isinstance(a, dict) else a) for a in alternatives or []]:
        toks = hearing.words(str(text or ""))
        heard |= set(toks) | set(hearing.as_menu_words(toks))
    if heard & hearing.ICE_WORDS:
        heard.add("ais")
    if heard & hearing.HOT_WORDS:
        heard.add("panas")
    return heard


def _sounds_like_one_of(word, heard):
    """Was this word perhaps said and written down wrongly by the phone? Not by a word the menu itself has:
    "kampung" was said as "kampung", it is not a mis-heard "kambing"."""
    w = hearing.sound(word)
    return any(len(h) >= 3 and not (len(h) >= 4 and h != word and h in hearing._MENU_WORDS)
               and SequenceMatcher(None, w, hearing.sound(h), autojunk=False).ratio() >= 0.72 for h in heard)


def _said_right_after(name, speech):
    """The word the customer said straight after this dish's name ("kampung" in "kuey teow goreng kampung")."""
    toks, want = hearing.as_menu_words(hearing.words(speech)), str(name or "").lower().split()
    for i in range(len(toks) - len(want)):
        if want and toks[i:i + len(want)] == want:
            return toks[i + len(want)]
    return None


def _keep_as_request(op, word, data):
    """A food word said with a dish, which is not part of the dish as the menu has it, is written on that dish
    as the customer's request - unless it belongs to another dish in the same sentence."""
    if not word or word not in hearing.FOOD_WORDS:
        return False
    mine = _key(op.get("with") if op.get("op") == "replace" else op.get("item")).split()
    if word in mine:
        return False
    for other in data.get("ops") or []:
        if other is not op and word in _key(other.get("with") or other.get("item")).split():
            return False
    notes = list(op.get("notes") or [])
    if word not in hearing.words(" ".join(str(n) for n in notes)):
        op["notes"] = notes + [word]
    return True


def no_unsaid_words(data, speech, alternatives=None):
    """"maggi goreng tak nak sayur" written as "maggi goreng pattaya" (RM3 more), "teh" written as "teh ais":
    when the menu has the item exactly as the customer said it, a word they never said is not added to it."""
    said = hearing.said_items(speech)
    if not said:
        return data
    heard = _heard_words(speech, alternatives)
    hinted = {name for _, name in hearing.hints(speech)}
    for o in data.get("ops") or []:
        if o.get("op") not in ("add", "replace"):
            continue
        field = "with" if o.get("op") == "replace" else "item"
        x = _key(o.get(field))
        if not x or x in said or x in hinted:
            continue                                  # said as written, or it sounds like what was said
        unsaid = [w for w in x.split() if w not in heard]
        if not unsaid or any(_sounds_like_one_of(w, heard) for w in unsaid):
            continue                                  # a mis-heard word is the AI's to settle
        y = " ".join(w for w in x.split() if w in heard)
        if y in MENU and y in said:
            print(f"[Brain] AI wrote '{x}' but the customer only said '{y}': using '{y}'")
            o[field] = y
            _keep_as_request(o, _said_right_after(y, speech), data)     # "... goreng kampung": kampung is kept
            continue
        # "maggi goreng" was said and the AI wrote "mee goreng mamak": a dish that WAS said word for word is
        # missing from the result, and it holds every word of the AI's dish that the customer did say
        chosen = {_key(p.get(f)) for p in data.get("ops") or [] for f in ("item", "with") if p.get(f)}
        said_of_x = set(x.split()) & heard
        fits = [m for m in said if m not in chosen and len(m.split()) >= 2 and said_of_x and said_of_x <= set(m.split())]
        if len(fits) == 1:
            print(f"[Brain] AI wrote '{x}' but the customer said '{fits[0]}': using '{fits[0]}'")
            o[field] = fits[0]
    return data


def not_a_new_dish(data, speech, order):
    """The customer repeats "nasi goreng ayam" (already ordered as nasi goreng ayam mamak) and the AI adds
    "ayam goreng" from the same words: words that name a dish already on the order are not a different,
    new dish. Only when the new dish was not itself said word for word."""
    ops = data.get("ops") or []
    if not order or not any(o.get("op") == "add" for o in ops):
        return data
    toks = hearing.as_menu_words(hearing.words(speech))
    said = hearing.said_items(speech)
    hinted = {name for _, name in hearing.hints(speech)}
    about = {}                                        # word position -> the ordered dish it names
    for l in order:
        name = str(l.get("name", "")).lower().split()
        for i in range(len(toks)):
            n = 0
            while n < len(name) and i + n < len(toks) and toks[i + n] == name[n]:
                n += 1
            if n >= 2:
                about.update({i + k: " ".join(name) for k in range(n)})
    if not about:
        return data
    keep = []
    for o in ops:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if x and len(x.split()) >= 2 and x not in said and x not in hinted:
            spots = [[i for i, t in enumerate(toks) if t == w] for w in x.split()]
            owners = {about.get(i) for where in spots for i in where}
            if all(spots) and None not in owners and x not in owners:
                print(f"[Brain] '{x}' was made from the words of {sorted(owners)}, already on the order: not added")
                continue
        keep.append(o)
    data["ops"] = keep
    return data


_ASKING = {"berapa", "harga", "ada", "apa", "apakah", "mana", "ke", "kah", "ka", "tak", "boleh", "macam", "bila",
           "kenapa", "siapa", "how", "what", "which", "price", "much", "is", "are", "do", "does", "can", "got"}


def named_dish_is_an_order(data, speech):
    """"... manis maggi goreng ayam" answered as a question about the dish: a dish named word for word, in a
    sentence with no asking word at all, is an order - it is written down."""
    if data.get("intent") != "question" or data.get("ops") or "?" in str(speech):
        return data
    if set(hearing.words(speech)) & _ASKING:
        return data
    named = [y for y in hearing.said_items(speech) if len(y.split()) >= 2]
    if named:
        print(f"[Brain] no question was asked and {named} was named: written as an order")
        data["ops"] = [{"op": "add", "item": y, "qty": 1, "notes": []} for y in named]
        data["intent"], data["answer"] = "order", None
    return data


# without one of these the customer did not ask for anything to be taken off or swapped
_CHANGE_WORDS = {
    "tukar", "tukarkan", "ganti", "gantikan", "change", "replace", "switch", "instead", "jadi", "jadikan", "buat",
    "bukan", "salah", "silap", "tersalah", "tersilap", "betulkan", "sepatutnya", "patutnya", "upgrade",
    "cancel", "kensel", "batal", "batalkan", "buang", "remove", "delete", "padam", "tolak", "kurangkan", "minus",
    "taknak", "takjadi", "jangan", "sorry", "maaf", "eh",
}
_CHANGE_PAIRS = {"tak jadi", "tak nak", "tak mahu", "tak mau", "tak payah", "x jadi", "x nak", "x mahu", "tarik balik"}


def _asks_for_a_change(speech, alternatives=None):
    for text in [speech] + [(a.get("text") if isinstance(a, dict) else a) for a in alternatives or []]:
        toks = hearing.words(str(text or ""))
        if set(toks) & _CHANGE_WORDS or any(" ".join(toks[i:i + 2]) in _CHANGE_PAIRS for i in range(len(toks) - 1)):
            return True
    return False


def changes_need_a_word(data, speech, alternatives=None, asked=None):
    """The customer repeats "nasi goreng ayam, teh o panas" and the AI swaps the nasi goreng for ayam goreng:
    nothing is taken off the order, and nothing is swapped, unless the customer used a word that asks
    for it (tukar, ganti, cancel, buang, tak jadi, tak nak, bukan, salah ...)."""
    ops = data.get("ops") or []
    if not any(o.get("op") in ("remove", "replace", "clear") for o in ops):
        return data
    if "wrong" in str(asked or "").lower() or _asks_for_a_change(speech, alternatives):
        return data                                   # they asked, or Aisha just asked which item is wrong
    said = hearing.said_items(speech)
    keep = []
    for o in ops:
        kind = o.get("op")
        if kind in ("remove", "clear"):
            print(f"[Brain] '{kind}' with no word asking for it: the order is left as it is")
            continue
        if kind == "replace":
            new, old = _key(o.get("with")), _key(o.get("item"))
            if new and new in said and old not in said:
                print(f"[Brain] '{new}' was said with no word asking for a swap: added, '{old}' stays")
                keep.append({"op": "add", "item": new, "qty": o.get("qty") or 1, "notes": o.get("notes") or []})
            else:
                print(f"[Brain] swap '{old}' -> '{new}' with no word asking for it: the order is left as it is")
            continue
        keep.append(o)
    data["ops"] = keep
    return data


_MORE_WORDS = hearing.NUMBER_WORDS | {"lagi", "tambah", "baru", "another", "more", "extra"}


def a_lone_menu_word(data, speech):
    """"maggi sup ayam" where the menu has maggi sup but no maggi sup ayam: the AI writes maggi sup and reports
    "ayam" as not on the menu, and Aisha would say "ayam tak ada dalam menu kami" - which is not true.
    One word the menu itself uses, said straight after a dish that was written, is kept on that dish as the
    customer's request ("Maggi Sup, ayam"). Said anywhere else it was simply not heard clearly."""
    keep = []
    for u in data.get("unmatched") or []:
        w = hearing.as_menu_words(hearing.words(str(u)))
        if len(w) != 1 or w[0] not in hearing.FOOD_WORDS:
            keep.append(u)
            continue
        placed = False
        for o in data.get("ops") or []:
            name = _key(o.get("with") if o.get("op") == "replace" else o.get("item"))
            if o.get("op") in ("add", "replace", "set_qty", "note") and name \
                    and _said_right_after(name, speech) == w[0] and _keep_as_request(o, w[0], data):
                print(f"[Brain] '{w[0]}' said with '{name}': kept as a request on it")
                placed = True
                break
        if not placed:
            data.setdefault("_unheard", []).append(str(u))
    data["unmatched"] = keep
    return data


def same_item_again(data, speech, order):
    """"roti bawang nak bawang sikit" while roti telur bawang is on the order: a remark about that
    item, said by a shorter name - not a second roti. Only when no number or "lagi/tambah" was said."""
    said = hearing.words(speech)
    if not order:
        return data
    more = any(w in _MORE_WORDS or w.isdigit() for w in said)
    on_order = [str(l.get("name", "")).lower() for l in order]
    for op in data.get("ops", []):
        as_new = op.get("op") == "add" and op.get("notes") and int(op.get("qty") or 1) == 1 and not more
        if not as_new and op.get("op") != "note":
            continue
        key = _key(op.get("item"))
        if not key or key in on_order:
            continue
        mine = set(key.split())
        longer = [n for n in on_order if mine < set(n.split())]
        if len(longer) == 1:
            print(f"[Brain] '{key}' said about '{longer[0]}' already on the order: note, not a new item")
            op.update({"op": "note", "item": longer[0]})
            op.pop("qty", None)
    return data


def already_ordered(speech, order):
    """Dishes on the order that the sentence names again - in full, or by the first three words of a longer
    name ("nasi goreng ayam" for nasi goreng ayam mamak). A customer repeating their order gets
    "dah ada dalam pesanan", not "boleh ulang?"."""
    said = hearing.as_menu_words(hearing.words(hearing.fix(speech)))
    other = [x for x in hearing.said_items(hearing.fix(speech))]
    out = []
    for l in order or []:
        name = str(l.get("name", "")).lower().split()
        if not name:
            continue
        for k in range(len(name), min(len(name), 3) - 1, -1):
            run = name[:k]
            at = next((i for i in range(len(said) - k + 1) if said[i:i + k] == run), None)
            if at is None:
                continue
            longer = any(x.split()[:k] == run and x != " ".join(name) and len(x.split()) > k
                         and said[at:at + len(x.split())] == x.split() for x in other)
            if not longer and l.get("name") not in out:
                out.append(l.get("name"))
            break
    return out


def check(data, speech, alternatives, order, asked=None):
    """Plain-code checks on what the AI returned, in a fixed order. The AI proposes; these make
    sure the customer's own words are what ends up on the order."""
    data = named_dish_is_an_order(data, speech)                    # a dish named plainly is written down
    # an "item" that is not on the menu is not an item: it is judged below as a side request or a missing dish
    heard = set(hearing.words(speech)) | set(hearing.as_menu_words(hearing.words(speech)))
    said_items = hearing.said_items(speech)
    keep = []
    for o in data.get("ops") or []:
        for field in ("item", "with"):
            if not o.get(field):
                continue
            key, extra = _resolve(o[field])
            if key:
                o[field] = key                                     # the name exactly as the menu has it
                wanted = field == ("with" if o.get("op") == "replace" else "item")
                if extra and any(w not in heard for w in extra.split()):
                    extra = None                                   # words the customer never said are not written
                if extra and wanted and o.get("op") in ("add", "replace", "note", "set_qty") \
                        and extra not in " ".join(str(n).lower() for n in o.get("notes") or []):
                    o["notes"] = list(o.get("notes") or []) + [extra]
        if o.get("op") == "add" and o.get("item") and not _key(o.get("item")):
            made_up = hearing.as_menu_words(hearing.words(str(o["item"])))
            taken = {str(x.get("item") or "").lower() for x in keep}
            really = [y for y in said_items if y not in taken and set(y.split()) <= set(made_up)]
            if really and any(w not in heard for w in made_up):
                # the AI invented part of this name ("roti canai kuah sardin"): use the item that was said
                print(f"[Brain] AI wrote '{o['item']}', which nobody said: using '{max(really, key=len)}'")
                o["item"] = max(really, key=len)
                o["notes"] = [n for n in (o.get("notes") or []) if all(w in heard for w in hearing.words(str(n)))]
                keep.append(o)
            elif str(o["item"]) not in data["unmatched"]:
                data["unmatched"].append(str(o["item"]))
        else:
            keep.append(o)
    data["ops"] = keep
    data = no_stand_ins(data, speech, alternatives)                 # never a substitute for a dish we lack
    data = no_unsaid_words(data, speech, alternatives)             # never a word the customer did not say
    data = changes_need_a_word(data, speech, alternatives, asked)  # nothing removed or swapped unasked
    data = not_a_new_dish(data, speech, order)                     # repeating a dish is not ordering another
    data = exact_names_win(data, speech, alternatives)             # names said word for word win
    data = repair(data, speech)                                    # a note that names an item is an item
    data = notes_guard.cancel_kept(data, speech, order)            # "tak jadi teh ais" removes it
    data = notes_guard.keep_requests(data, speech, order)          # a request that was said is written down
    data = notes_guard.sides_are_notes(data, speech, order)        # "kuah kari campur dal" is a note
    data = notes_guard.temperature_kept(data, speech)              # "ais" / "panas" after a drink is kept
    data = same_item_again(data, speech, order)                    # a remark about an item already ordered
    data = a_lone_menu_word(data, speech)                          # "ayam" alone is never "not on the menu"
    heard_nothing = [str(u) for u in data.get("unmatched") or []]
    data["unmatched"] = notes_guard.real_unmatched(data.get("unmatched"), speech)
    # what was said but could not be read: kept for the record, and Aisha says that she missed something
    data["noise"] = [u for u in heard_nothing if u not in data["unmatched"]] + data.pop("_unheard", [])
    return data


TIMEOUT_S = float(os.getenv("BRAIN_TIMEOUT", "6"))      # longest wait for one model
BUDGET_S = float(os.getenv("BRAIN_BUDGET", "11"))       # longest wait for all models together


def understand(speech, alternatives, order, asked, clients):
    """clients: list of (label, openai_client, model). First one that answers wins.
    Returns the parsed dict, or None if no AI could be reached in time."""
    heard_as = speech
    speech = hearing.fix(speech)                                   # known mishearings put right first
    alternatives = [dict(a, text=hearing.fix(a.get("text"))) if isinstance(a, dict) else hearing.fix(a)
                    for a in alternatives or []]
    speech, alternatives = hearing.best_hearing(speech, alternatives)   # the reading that makes sense here
    if speech != heard_as:
        print(f"[Hearing] '{heard_as}' read as '{speech}'")
    user = build_user_prompt(speech, alternatives, order, asked)
    started = time.monotonic()
    for label, client, model in clients:
        if not client:
            continue
        left = BUDGET_S - (time.monotonic() - started)
        if left < 1.5:
            print(f"[Brain] out of time after {BUDGET_S:.0f}s, skipping {label}:{model}")
            break
        try:
            fast = client.with_options(timeout=min(TIMEOUT_S, left), max_retries=0)   # never keep a customer waiting
            resp = fast.chat.completions.create(
                model=model, temperature=0, max_tokens=600,
                response_format={"type": "json_object"},
                messages=[{"role": "system", "content": SYSTEM}, {"role": "user", "content": user}],
                **_extra(model),
            )
            data = _parse(resp.choices[0].message.content)
            if data is not None:
                data = check(data, speech, alternatives, order, asked)
                data["_by"] = f"{label}:{model}"
                data["_read_as"] = speech
                data["_alts"] = [str((a.get("text") if isinstance(a, dict) else a) or "") for a in alternatives or []][:4]
                print(f"[Brain] {label}:{model} '{speech}' -> {json.dumps({k: v for k, v in data.items() if k != '_by'}, ensure_ascii=False)}")
                return data
            print(f"[Brain] {label}:{model} returned unusable JSON")
        except Exception as e:
            print(f"[Brain] {label}:{model} failed: {e}")
    return None


def _extra(model):
    """Per-model request options (newer Qwen models think before answering unless told not to)."""
    if re.match(r"qwen(3|4)", model) or model in ("qwen-plus-latest",):
        return {"extra_body": {"enable_thinking": False}}
    return {}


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


# words an AI-written name may carry besides the menu name; they are kept as a note
_NAME_EXTRAS = {"kosong", "garing", "tarik", "kaw", "pekat", "cair", "panas", "ais", "suam", "besar", "kecil", "biasa",
                "kurang", "manis", "lebih", "pedas", "tak", "nak", "sikit", "banjir", "bungkus", "tapau", "special",
                "spesial", "gula", "susu", "ice", "hot"}


@lru_cache(maxsize=4096)
def _resolve(name):
    """(menu key, extra words to keep as a note) for a name the AI wrote; (None, None) when it is not
    on the menu. The older menu checker guesses freely ("ayam masak lemak" -> "ayam masak madu",
    "ikan bakar" -> "ikan masak kari"); here a guess is accepted only when no word of the name is
    swapped or silently dropped."""
    raw = str(name or "").lower().strip()
    if not raw:
        return None, None
    r = validate_menu_item(raw)
    if not r.get("valid"):
        return None, None
    key = r["item_key"]
    if not r.get("corrected_from"):
        return key, None                              # on the menu as written (or a known alias)
    said = hearing.as_menu_words(hearing.words(raw))
    if " ".join(said) in MENU:
        return " ".join(said), None
    shuffled = hearing._SAME_WORDS.get(tuple(sorted(said)))
    if shuffled:
        return shuffled, None                         # same words in another order ("teh o ais limau")
    keyw = key.split()
    near = hearing.nearest(said)
    if near:
        return near[0], None                          # another spelling of a menu name
    for n in range(len(said) - 1, 0, -1):             # a menu item followed by a side request: "roti canai kuah dal"
        head = " ".join(said[:n])
        if head in MENU:                              # only the longest menu name the words start with
            if said[n] in notes_guard._SIDE and said[n] != "ais":
                return head, " ".join(said[n:])
            rest = said[n:]
            if not set(head.split()) <= set(keyw) and all(w in _NAME_EXTRAS for w in rest):
                # "kopi o panas": the guess "kopi panas" (with milk) loses the "o"; it is kopi o, panas
                temp, other = notes_guard.temperature(rest)
                if temp and f"{head} {temp}" in MENU:
                    return f"{head} {temp}", (" ".join(other) or None)
                return head, " ".join(rest)
            break
    if any(w not in keyw and w not in _NAME_EXTRAS and w not in hearing.NUMBER_WORDS for w in said):
        return None, None                             # a word would be swapped or lost: not on the menu
    extra = [w for w in said if w not in keyw and w in _NAME_EXTRAS and w != "biasa"]
    temp, rest = notes_guard.temperature(extra)
    if temp and f"{key} {temp}" in MENU:              # "teh c kosong ais" is teh c ais, kosong
        key, extra = f"{key} {temp}", rest
    return key, (" ".join(extra) or None)


def _key(name):
    return _resolve(name)[0]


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
    """Models tried in order. BRAIN_MODEL may list several, comma separated."""
    models = [m.strip() for m in os.getenv("BRAIN_MODEL", DEFAULT_MODELS).split(",") if m.strip()]
    return [("qwen", qwen_client, m) for m in models] + [("deepseek", deepseek_client, "deepseek-chat")]
