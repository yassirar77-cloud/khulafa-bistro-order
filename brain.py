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
import speech_guard
from menu_validator import validate_menu_item
from order_engine import MENU

DEFAULT_MODELS = "qwen-plus,qwen-flash"
MAX_NOTE_LEN = 60
MAX_NOTES_PER_LINE = 6


def _menu_block():
    by_cat = {}
    for name, m in MENU.items():
        price = f"{m['price']:.2f}" + (f", bungkus {m['takeaway_price']:.2f}" if m.get("takeaway_price") else "")
        by_cat.setdefault(m.get("category", "other"), []).append(f"{name} ({price})")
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
- "kambing satu plate", "daging ala carte", "ayam asing": the dish ALONE, with no rice - an item of [lauk], never nasi,
  murtabak or mee. "plate" and "ala carte" are not notes.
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
            toks = hearing.as_menu_words(hearing.words(speech))
            at = _span(toks, words)
            u_spans = [_span(toks, hearing.as_menu_words(u)) for u in unmatched]
            if at and not any(sp and sp[0] <= at[0] and at[1] <= sp[1] for sp in u_spans):
                unsaid = []                           # "english maggi" + Maggi Goreng Ayam said in full after it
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
    mine = (_key(op.get("with") if op.get("op") == "replace" else op.get("item")) or "").split()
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
    # a sound-alike that takes a word away from a dish said word for word is no sound-alike: "maggi goreng ayam
    # telur" is Maggi Goreng Ayam and an egg, never Mee Goreng Ayam Telur Mata (Jakel T11, 21 Dec)
    hinted = {name for phrase, name in hearing.hints(speech)
              if not any(_span(phrase.split(), m.split()) and not set(m.split()) <= set(name.split()) for m in said)}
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
            continue
        # "maggi goreng ayam telur separuh masak" written as "mee goreng ayam telur mata" (Jakel T11, 21 Dec): the
        # dish said word for word is written, and what was said after it is its request
        toks = hearing.as_menu_words(hearing.words(speech))
        fits = []
        for m in said:
            sp = _span(toks, m.split())
            if m in chosen or len(m.split()) < 2 or not sp or len(said_of_x & set(m.split())) < 2:
                continue
            tail = toks[sp[1]:]
            if (said_of_x - set(m.split())) <= set(tail):
                fits.append((m, tail))
        if len(fits) == 1:
            m, tail = fits[0]
            tail = [w for w in tail if w not in _FILLER]
            print(f"[Brain] AI wrote '{x}' but the customer said '{m}' then '{' '.join(tail)}': using '{m}'")
            o[field] = m
            if tail and all(w in heard for w in tail) and not any(w in _NUM or w.isdigit() for w in tail):
                said_after = " ".join(tail)
                o["notes"] = [said_after] + [str(n) for n in o.get("notes") or []
                                             if not set(hearing.words(str(n))) <= set(tail)]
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
        # "coffee" is read as "kopi", in the menu's Bru Coffee too (Bistro T26, 25 Dec)
        name = hearing.as_menu_words(str(l.get("name", "")).lower().split())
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


# ── drink here or take away, said about something already on the order ──
# "minum sini", "minum di kedai", "makan kat sini", "duduk sini", "dine in"
DINE_IN = re.compile(r"\b(?:minum|makan|duduk)\s+(?:(?:di|kat|dekat|dalam)\s+)?(?:sini|situ|kedai|restoran|restaurant)\b"
                     r"|\bdine\s*-?\s*in\b|\b(?:tak|tidak|x)\s+(?:nak\s+|payah\s+|mahu\s+)?(?:bungkus|tapau)\b", re.I)
_PLAIN_MINUM = re.compile(r"\bminum\b", re.I)
_NUM = {"satu": 1, "se": 1, "one": 1, "dua": 2, "two": 2, "tiga": 3, "three": 3, "empat": 4, "four": 4, "lima": 5,
        "five": 5, "enam": 6, "six": 6, "tujuh": 7, "seven": 7, "lapan": 8, "eight": 8, "sembilan": 9, "nine": 9,
        "sepuluh": 10, "ten": 10}


def here_note(key):
    """The note for "to have here": "minum sini" on a drink, "makan sini" on food."""
    return "minum sini" if str((MENU.get(key) or {}).get("category")) == "drink" else "makan sini"


def _away(texts):
    import order_engine
    return order_engine.takeaway_said(list(texts))


def _number(toks):
    for t in toks:
        if t.isdigit() and 0 < int(t) <= 20:
            return int(t)
        if t in _NUM:
            return _NUM[t]
    return None


def _spans(toks, names):
    """Where each named menu item stands in the sentence: [(start, end, name)], longest names first, no overlaps."""
    taken, out = set(), []
    for name in sorted(set(names), key=lambda n: -len(n.split())):
        n = name.split()
        for i in range(len(toks) - len(n) + 1):
            if toks[i:i + len(n)] == n and not taken & set(range(i, i + len(n))):
                taken |= set(range(i, i + len(n)))
                out.append((i, i + len(n), name))
    return sorted(out)


def _how_wanted(toks, spans, k):
    """("away" | "here" | None, quantity) for the k-th named item: the words after it (up to the next item) decide,
    else the words before it (back to the one before)."""
    start, end, _ = spans[k]
    after = toks[end:spans[k + 1][0] if k + 1 < len(spans) else len(toks)]
    before = toks[spans[k - 1][1] if k else 0:start]
    for part in (after, before):
        text = " ".join(part)
        if DINE_IN.search(text):
            return "here", _number(after) or _number(before[-2:])
        if _away([text]):
            return "away", _number(after) or _number(before[-2:])
    for part in (after, before):
        if _PLAIN_MINUM.search(" ".join(part)):
            return "minum", _number(after) or _number(before[-2:])
    return None, _number(after) or _number(before[-2:])


def here_notes_plain(data):
    """"untuk makan di kedai" on a teh tarik is written "minum sini"; "dine in" on a nasi is "makan sini"."""
    for o in data.get("ops") or []:
        key = _key(o.get("with") if o.get("op") == "replace" else o.get("item"))
        notes = o.get("notes") or []
        if key and any(DINE_IN.search(str(n)) and not _away([n]) for n in notes):
            plain = here_note(key)
            o["notes"] = [plain if DINE_IN.search(str(n)) and not _away([n]) else n for n in notes]
            o["notes"] = [n for i, n in enumerate(o["notes"]) if n not in o["notes"][:i]]
    note = str(data.get("order_note") or "")
    if note and len(hearing.words(note)) <= 2 and (_away([note]) or DINE_IN.search(note)) \
            and any(_away(o.get("notes") or []) == bool(_away([note])) and o.get("notes")
                    for o in data.get("ops") or [] if o.get("op") == "add"):
        data["order_note"] = None                     # "tapau" was said for that drink, and is written on it
    return data


def here_or_away_is_a_new_line(data, speech, order):
    """"teh tarik bungkus" is on the order, then "satu teh tarik nak minum di kedai": a second teh tarik, to drink
    here - not a repeat ("dah ada dalam pesanan") and not a note on the bungkus one. The same the other way round.
    Only for an item named in full, already on the order only the other way, that the AI did not add as such."""
    if not order:
        return data
    toks = hearing.as_menu_words(hearing.words(speech))
    spans = _spans(toks, [y for y in hearing.said_items(speech) if y in MENU])
    ops = data.setdefault("ops", [])
    for k, (_, _, x) in enumerate(spans):
        lines = [l for l in order if str(l.get("name", "")).lower() == x]
        if not lines:
            continue
        how, qty = _how_wanted(toks, spans, k)
        words_said = set(hearing.words(speech))
        if qty is None and not words_said & {"lagi", "tambah", "another", "more", "satu"} \
                and words_said & {"tu", "itu", "tadi", "yang"}:
            continue                                         # "teh tarik tu bungkus": about the one ordered
        lines_away = [_away(l.get("modifiers") or []) for l in lines]
        if how == "minum" and all(lines_away):
            how = "here"                                     # "teh tarik nak minum" after a bungkus teh tarik
        if how not in ("here", "away") or (how == "away") in lines_away:
            continue                                         # a line wanted this way is already there
        mine = [o for o in ops if _key(o.get("item")) == x and o.get("op") in ("add", "note", "set_qty")]
        if any(o.get("op") == "add" and _away(o.get("notes") or []) == (how == "away") for o in mine):
            continue                                         # the AI already added it the right way
        note = "bungkus" if how == "away" else here_note(x)
        for o in mine:                                       # not a note or a new count on the other line
            ops.remove(o)
        print(f"[Brain] '{x}' is on the order the other way; asked for {note}: a new line")
        ops.append({"op": "add", "item": x, "qty": qty or 1, "notes": [note]})
    return data


def no_copy_of_the_order(data, speech, alternatives, order):
    """"lagi" alone, and the AI wrote every line of the order again. An item added that is already on the order,
    while not one of its words (or a word that sounds like one) was said, is a copy: it is not added - unless a
    number was said and it is the only thing added ("satu lagi")."""
    if not order:
        return data
    ops = data.get("ops") or []
    adds = [o for o in ops if o.get("op") == "add"]
    on = {str(l.get("name", "")).lower() for l in order}
    heard = _heard_words(speech, alternatives)
    hinted = {name for _, name in hearing.hints(speech)}
    said_number = _number(hearing.words(speech)) is not None
    keep = []
    for o in ops:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if x and x in on and x not in hinted and not (said_number and len(adds) == 1) \
                and not any(w in heard or (len(w) >= 3 and _sounds_like_one_of(w, heard)) for w in x.split()):
            print(f"[Brain] '{x}' was not said, and is already on the order: not added again")
            continue
        keep.append(o)
    data["ops"] = keep
    return data


_KANDAR_PLAIN = {"biasa", "kosong", "putih", "saja", "sahaja", "je", "jer"}


def nasi_kandar(data, speech):
    """No shop has a "nasi kandar" button: the plate is rung by its main dish ("nasi kandar ayam goreng" is
    Nasi Ayam, with "ayam goreng" written on it; "nasi kandar ikan" is Nasi Putih Ikan; "nasi kandar biasa" is
    Nasi Putih). A nasi kandar the AI could not place is put on the order that way, never "tak ada dalam menu"."""
    toks = hearing.as_menu_words(hearing.words(speech))
    keep = []
    for u in data.get("unmatched") or []:
        w = hearing.as_menu_words(hearing.words(str(u)))
        if "kandar" not in w:
            keep.append(u)
            continue
        rest = [x for x in w[w.index("kandar") + 1:] if x not in ("nak", "satu", "dua", "tiga")]
        found = None
        if not rest:
            # "nasi kandar" with no dish named: plain rice is not what they mean - Aisha asks which dish
            print(f"[Brain] '{u}' names no dish: Aisha asks which one")
            data["_ask"] = "kandar"
            continue
        if rest[0] in _KANDAR_PLAIN:
            found = ("nasi putih", rest[1:])
        else:
            for n in range(len(rest), 0, -1):
                for pre in ("nasi ", "nasi putih "):
                    if pre + " ".join(rest[:n]) in MENU:
                        found = (pre + " ".join(rest[:n]), rest[n:])
                        break
                if found:
                    break
        if not found and rest and "nasi putih" in MENU:
            found = ("nasi putih", rest)              # "nasi kandar sambal sotong": the lauk is written on the plate
        if not found or found[0] not in MENU:
            keep.append(u)
            continue
        name, left = found
        at = next((i for i in range(len(toks) - len(w) + 1) if toks[i:i + len(w)] == w), None)
        after = []
        if at is not None:
            others = {i for y in hearing.said_items(speech) for i, _ in enumerate(toks)
                      if toks[i:i + len(y.split())] == y.split() and i >= at + len(w)}
            for i in range(at + len(w), len(toks)):
                if i in others or toks[i].isdigit() or toks[i] in _NUM \
                        or toks[i] in ("nasi", "kandar", "dengan", "dan", "sama", "and", "with", "pastu"):
                    break
                after.append(toks[i])
        qty = _number(toks[at + len(w) + len(after):at + len(w) + len(after) + 2]) if at is not None else None
        if qty is None and at:
            qty = _number(toks[max(0, at - 1):at])
        notes = ([" ".join(rest)] if left or (name == "nasi putih" and rest and rest[0] not in _KANDAR_PLAIN) else []) \
            + ([" ".join(after)] if 0 < len(after) <= 4 else [])
        if any(o.get("op") == "add" and _key(o.get("item")) == name and o.get("_kandar") for o in data.get("ops") or []):
            continue                                  # "nasi kandar biasa, nasi kandar": the same plate said twice
        print(f"[Brain] '{u}' is rung as '{name}'" + (f" with '{notes[0]}'" if notes else ""))
        said = "nasi kandar " + " ".join(rest[:len(rest) - len(left)] if rest[0] not in _KANDAR_PLAIN else rest[:1])
        data.setdefault("ops", []).append({"op": "add", "item": name, "qty": qty or 1, "notes": notes, "said": said,
                                           "_kandar": True})
    data["unmatched"] = keep
    return data


_WORD_NUM = {w: n for w, n in _NUM.items()}
_COUNTERS = {"keping", "biji", "cawan", "gelas", "pinggan", "mangkuk", "cup", "cups", "pcs", "piece", "pieces"}
_FILLER = {"saya", "nak", "bagi", "kasi", "minta", "tolong", "dik", "kak", "bang", "boss", "bos", "ya", "la", "lah",
           "je", "jer", "pun", "juga", "please", "pls", "eh", "ha", "lagi", "tambah", "another", "more", "one", "add"}


_KANDAR_WORDS = hearing.PLATE_DISHES | {"goreng", "masak", "madu", "rempah", "kari", "merah", "kicap", "bakar", "rendang",
                                        "kurma", "berlada", "sambal", "kunyit", "hitam", "biasa", "kosong", "putih"}


def _built_from(name, span_words, said_elsewhere):
    """Was this dish written out of the words of one part of the sentence (and not said word for word elsewhere)?"""
    return bool(name) and name not in said_elsewhere and bool(set(name.split()) & set(span_words))


def kandar_said(data, speech):
    """"nasi kandar ayam" was said and the AI wrote Nasi Goreng Ayam (fried rice) for it, with nothing reported
    as missing. Whatever the AI made of the words "nasi kandar ...", they are read by the shop's own rule
    (see nasi_kandar): the AI's dish for them is taken off and the plate is rung by its main dish."""
    toks = hearing.as_menu_words(hearing.words(speech))
    if "kandar" not in toks or any("kandar" in k for k in MENU):
        return data
    if any("kandar" in hearing.as_menu_words(hearing.words(str(u))) for u in data.get("unmatched") or []):
        return data                                   # the AI reported it: nasi_kandar reads it
    at = toks.index("kandar")
    start = at - 1 if at and toks[at - 1] == "nasi" else at
    end = at + 1
    while end < len(toks) and end - at <= 4 and toks[end] in _KANDAR_WORDS:
        end += 1
    # "nasi kandar ayam bawang": the menu's own Nasi Ayam Bawang - the words that go on naming a plate belong to it
    plate = lambda words: any(n == p + " ".join(words) or n.startswith(p + " ".join(words) + " ")
                              for n in MENU for p in ("nasi ", "nasi putih "))
    while end < len(toks) and end - at <= 5 and end > at + 1 and plate(toks[at + 1:end + 1]):
        end += 1
    span = toks[start:end]
    elsewhere = set(hearing.said_items(" ".join(toks[:start])) + hearing.said_items(" ".join(toks[end:])))
    keep = []
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if x and _built_from(x, span, elsewhere):
            print(f"[Brain] '{x}' was written for '{' '.join(span)}': read as nasi kandar instead")
            continue
        keep.append(o)
    data["ops"] = keep
    data.setdefault("unmatched", []).append(" ".join(["nasi"] * (start == at) + span))
    data["noise"] = [n for n in data.get("noise") or [] if "kandar" not in hearing.as_menu_words(hearing.words(str(n)))]
    return data


def rice_with_fried(data, speech, order=None):
    """"nasi ayam goreng": rice with fried chicken - Nasi Ayam with "ayam goreng" written on it, the way
    "nasi kandar ayam goreng" is rung. Never Nasi Goreng Ayam (fried rice, a different dish and price)."""
    toks = hearing.as_menu_words(hearing.words(speech))
    for i in range(len(toks) - 2):
        plate = hearing.plate_with_fried(toks[i:i + 3])
        if not plate or (i and toks[i - 1] == "kandar"):
            continue
        if any(" ".join(toks[i:i + n]) in MENU for n in range(4, 7)):
            continue                                  # a longer menu name said word for word
        span = toks[i:i + 3]
        elsewhere = set(hearing.said_items(" ".join(toks[:i])) + hearing.said_items(" ".join(toks[i + 3:])))
        ops = data.get("ops") or []
        note = f"{toks[i + 1]} goreng"
        if any(str(l.get("name", "")).lower() == plate for l in order or []) and _number(toks) is None \
                and not set(toks) & {"lagi", "tambah"}:
            # the plate is already on the order: they are saying which one it is - written on that plate
            print(f"[Brain] '{' '.join(span)}' said about the '{plate}' already ordered: '{note}' is written on it")
            data["ops"] = [o for o in ops if not (o.get("op") in ("add", "replace")
                                                  and _built_from(_key(o.get("with") or o.get("item")), span, elsewhere))]
            data["ops"].append({"op": "note", "item": plate, "notes": [note]})
            continue
        mine = [o for o in ops if o.get("op") == "add" and _built_from(_key(o.get("item")), span, elsewhere)]
        if any(o.get("op") in ("remove", "replace", "note", "set_qty") for o in ops) and not mine:
            continue                                  # said about a dish already ordered
        qty = next((int(o.get("qty") or 1) for o in mine), None) or _number(toks[i + 3:i + 5]) or _number(toks[max(0, i - 1):i]) or 1
        notes = [note] + [n for o in mine for n in (o.get("notes") or []) if str(n).lower() != note]
        print(f"[Brain] '{' '.join(span)}' is rung as '{plate}' with '{note}'")
        at = ops.index(mine[0]) if mine else len(ops)
        data["ops"] = [o for o in ops if o not in mine]
        data["ops"].insert(min(at, len(data["ops"])), {"op": "add", "item": plate, "qty": qty, "notes": notes})
        data["unmatched"] = [u for u in data.get("unmatched") or []
                             if not set(hearing.as_menu_words(hearing.words(str(u)))) <= set(span)]
        if data.get("intent") in ("unclear", "other", None):
            data["intent"] = "order"
    return data


# everyday words said around an order; they are not a mis-heard dish
_EVERYDAY = {
    "minum", "makan", "sini", "situ", "sana", "kedai", "dekat", "dalam", "sekarang", "nanti", "abang", "akak", "adik",
    "encik", "puan", "terima", "kasih", "thank", "thanks", "you", "hello", "helo", "hai", "okay", "okey", "apa", "mana",
    "macam", "sahaja", "sedap", "lapar", "haus", "kawan", "orang", "semua", "meja", "table", "nombor", "number", "tadi",
    "sorry", "maaf", "betul", "salah", "bukan", "tunggu", "kejap", "sekejap", "cepat", "lambat", "anak", "budak", "dine",
    "take", "away", "here", "want", "give", "have", "that", "this", "just", "only", "also", "then", "saja", "sekali",
    "punya", "letak", "buat", "jadi", "kalau", "sebab", "pulak", "pula", "dah", "sudah", "belum", "lepas", "pastu",
}


def _unknown(t):
    """A word that means nothing here: not a menu word, not a number, not a word used when ordering or in
    everyday talk around an order."""
    return len(t) >= 4 and t.isalpha() and t not in _EVERYDAY and not (
        hearing._order_word(t) or t in hearing.FOOD_WORDS or t in hearing.OFF_MENU_FOODS or t in _FILLER
        or t in _CHANGE_WORDS or t in _NUM)


def no_guess_for_an_unknown_word(data, speech, alternatives=None):
    """"nasi kanda ayam" written as Nasi Goreng Ayam, "nasi goreng r mugan" as Nasi Goreng Kampung: the customer
    said a word that means nothing here, and the AI put a menu word in its place that does not even sound
    like it. That is a guess, and the customer would get a dish they did not name: it is not written.
    Aisha says she did not hear that part clearly, so it is said again."""
    toks = hearing.as_menu_words(hearing.words(speech))
    if not any(_unknown(t) for t in toks):
        return data
    heard = _heard_words(speech, alternatives)
    said = hearing.said_items(speech)
    hinted = {name for _, name in hearing.hints(speech)}
    keep = []
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if not x or len(x.split()) < 2 or x in said or x in hinted:
            keep.append(o)
            continue
        mine = x.split()
        unsaid = [w for w in mine if w not in heard and w in hearing.FOOD_WORDS]
        spots = [i for i, t in enumerate(toks) if t in mine]
        if not unsaid or not spots or any(_sounds_like_one_of(w, heard) for w in mine if w not in heard):
            keep.append(o)
            continue
        a, b = min(spots), max(spots)
        while b + 1 < len(toks) and (_unknown(toks[b + 1]) or (len(toks[b + 1]) == 1 and toks[b + 1] not in "oc")):
            b += 1                                    # the unknown words said straight after it are part of it
        while a and _unknown(toks[a - 1]):
            a -= 1
        strange = [t for t in toks[a:b + 1] if _unknown(t)]
        # "fresh oren" for Fresh Orange: the strange word is the dish's own word as the phone wrote it
        if any(t[:2] == w[:2] or SequenceMatcher(None, hearing.sound(t), hearing.sound(w), autojunk=False).ratio() >= 0.55
               for t in strange for w in mine if w not in heard):
            keep.append(o)
            continue
        if not strange:
            keep.append(o)
            continue
        phrase = " ".join(toks[a:b + 1])
        print(f"[Brain] '{x}' is a guess for '{phrase}' ({unsaid} was never said): not written")
        data.setdefault("_unheard", []).append(phrase)
    data["ops"] = keep
    return data


def not_the_line_again(data, speech, alternatives, order):
    """The customer names a drink that is on the order and the AI writes it once more WITH the request that is
    already on it ("tak nak biji"), although that request was not said this time: the AI is pointing at the
    line that is already there. It is not a second drink."""
    if not order:
        return data
    heard = _heard_words(speech, alternatives)
    if _number(hearing.words(speech)) is not None or heard & {"lagi", "tambah", "another", "more", "extra"}:
        return data
    keep = []
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        notes = clean_notes(o.get("notes"))
        if x and notes and int(o.get("qty") or 1) == 1:
            unsaid = [n for n in notes if not set(hearing.words(n)) & heard]
            on_line = any(str(l.get("name", "")).lower() == x and all(n in (l.get("modifiers") or []) for n in unsaid)
                          for l in order)
            if unsaid and on_line:
                print(f"[Brain] '{x}' with {unsaid}, which was not said this time, is the one already ordered: not added again")
                continue
        keep.append(o)
    data["ops"] = keep
    return data


_JOINERS = {"dengan", "dan", "sama", "and", "with", "pastu", "lepas", "tu", "itu", "ni", "ini", "yang", "order", "mahu", "mau"}


def said_again(ops, speech, last_said, order):
    """The customer says the same thing again straight after Aisha answered - because the answer was wrong, or
    they were not sure she heard. Saying it twice is not ordering it twice: more of a dish is asked for with a
    number or "lagi" ("satu lagi", "tambah satu"). Returns (ops without the repeats, names said again)."""
    toks = hearing.as_menu_words(hearing.words(speech))
    before = set(hearing.as_menu_words(hearing.words(last_said or "")))
    mine = [t for t in toks if t not in _FILLER and t not in _JOINERS]
    if not order or not mine or not before or any(t in _MORE_WORDS or t.isdigit() for t in toks):
        return ops, []
    # "roti canai dua", then "roti canai double" (Signature T38, 24 Dec): "double" is the same two, said again
    twice = "double" in mine and "double" not in before and bool(before & {"dua", "two", "2"})
    if not all(t in before or (twice and t == "double") for t in mine):
        return ops, []
    if twice:
        two = {str(l.get("name", "")).lower() for l in order if int(l.get("qty") or 1) == 2}
        if not all(_key(o.get("item")) in two and _key(o.get("item")) + " double" not in MENU
                   for o in ops or [] if o.get("op") == "add" and "double" in clean_notes(o.get("notes"))):
            return ops, []
    on = {str(l.get("name", "")).lower(): l.get("name") for l in order}
    keep, again = [], []
    for o in ops or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if x and x in on and int(o.get("qty") or 1) == 1:
            print(f"[Brain] '{speech}' was said just before too: '{x}' is not added a second time")
            if on[x] not in again:
                again.append(on[x])
            continue
        y = _key(o.get("item")) if o.get("op") in ("note", "set_qty") else None
        line = next((l for l in order if str(l.get("name", "")).lower() == y), None) if y else None
        if line and (o["op"] == "note" or int(o.get("qty") or 0) == int(line.get("qty") or 1)):
            # pointing at the line again: nothing new unless a request is not on it yet. A word of another dish's
            # own name ("kosong" of Ais Kosong) is no request.
            others = {w for n in on if n != y for w in n.split()}
            new = [n for n in clean_notes(o.get("notes")) if n not in (line.get("modifiers") or [])
                   and not set(hearing.words(n)) <= others and not (twice and n == "double")]
            if not new:
                print(f"[Brain] '{speech}' was said just before too: '{y}' stays as it is")
                if on[y] not in again:
                    again.append(on[y])
                continue
        keep.append(o)
    return keep, again


def a_named_item_is_not_a_note(data, speech, order):
    """"teh ais ais kosong": two drinks, a Teh Ais and an Ais Kosong - the AI wrote one Teh Ais with the note
    "kosong". A menu item said word for word, missing from the result, whose words were left as a note on
    another item, is that item."""
    said = [y for y in hearing.said_items(speech) if len(y.split()) >= 2 and y in MENU]
    ops = data.get("ops") or []
    chosen = {_key(o.get(f)) for o in ops for f in ("item", "with") if o.get(f)}
    on = {str(l.get("name", "")).lower() for l in order or []}
    toks = hearing.as_menu_words(hearing.words(speech))
    for y in said:
        if y in chosen or y in on:
            continue
        for o in ops:
            if o.get("op") not in ("add", "note") or _key(o.get("item")) == y:
                continue
            mine = [n for n in clean_notes(o.get("notes")) if set(hearing.words(n)) < set(y.split())]   # part of the name ("kosong"), never a whole request ("ayam goreng")
            if not mine:
                continue
            at = next((i for i in range(len(toks) - len(y.split()) + 1) if toks[i:i + len(y.split())] == y.split()), None)
            qty = _number(toks[at + len(y.split()):at + len(y.split()) + 1]) if at is not None else None
            print(f"[Brain] '{y}' was said; {mine} on '{o.get('item')}' was that item: written as its own line")
            o["notes"] = [n for n in clean_notes(o.get("notes")) if n not in mine]
            ops.append({"op": "add", "item": y, "qty": qty or 1, "notes": []})
            chosen.add(y)
            break
    data["ops"] = ops
    return data


def nothing_of_it_was_said(data, speech, alternatives=None, order=None):
    """"Tok garing satu" written as Teh C Ais (Bistro T82, 19 Dec): not one word of the dish was said, nor anything
    that sounds like one. That is not hearing, it is a guess: it is not written, and Aisha says she missed it."""
    heard = _heard_words(speech, alternatives)
    if not heard or (set(hearing.words(speech)) & _CHANGE_WORDS and order):
        return data
    hinted = {name for _, name in hearing.hints(speech)}
    on = {_key(l.get("name")) for l in order or []}               # "satu lagi" points at a line already there
    keep = []
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if not x or x in hinted or x in on or x not in MENU:
            keep.append(o)
            continue
        mine = [w for w in x.split() if len(w) >= 3 and w not in {"ais", "panas", "set", "besar", "jumbo", "biasa", "kosong"}]
        loose = lambda w: any(SequenceMatcher(None, hearing.sound(w), hearing.sound(h), autojunk=False).ratio() >= 0.6
                              for h in heard if len(h) >= 3)
        if not mine or any(w in heard or loose(w) for w in mine):
            keep.append(o)
            continue
        print(f"[Brain] '{x}': not one word of it was said in '{speech}': not written")
        data.setdefault("_unheard", []).append(speech)
    data["ops"] = keep
    return data


def never_a_staff_item(data):
    """"tanduri ayam satu" written as Ayam Tandori Staff (Sek 6 T47, 19 Dec): a staff-price item is for the
    staff's own meals at the till, never for a customer at a table."""
    keep = []
    for o in data.get("ops") or []:
        x = (_key(o.get("item")) if o.get("op") in ("add", "replace") else "") or ""      # None: not on the menu
        w = (_key(o.get("with")) if o.get("op") == "replace" else "") or ""
        if "staff" in x.split() and o.get("op") == "add" or "staff" in w.split():
            print(f"[Brain] '{x or w}' is a staff item: not written for a customer")
            data.setdefault("unmatched", []).append((w or x).replace(" staff", ""))
            continue
        keep.append(o)
    data["ops"] = keep
    return data


_PLAIN_REQUESTS = {"pedas", "kurang", "manis", "bungkus", "panas", "ais", "suam", "biasa"}


def what_the_ai_could_not_place(data, speech, order):
    """"Maggi goreng pedas tambah telur dadar satu" (Bistro T88, 19 Dec): the AI wrote "maggie goreng pedas" as
    a dish it could not find, three times, while Maggi Goreng is on the menu and was said word for word. A menu
    name said word for word that the AI set aside as unknown is written."""
    lost = [hearing.fix(str(u)).lower().replace("maggie", "maggi") for u in (data.get("unmatched") or []) + (data.get("noise") or [])]
    if not lost:
        return data
    ops = data.get("ops") or []
    chosen = {_key(o.get(f)) for o in ops for f in ("item", "with") if o.get(f)}
    toks = hearing.as_menu_words(hearing.words(speech))
    for u in lost:
        ut = hearing.as_menu_words(hearing.words(u))
        best, start = None, 0
        menu_words = {w for k in MENU for w in k.split()}
        for start in range(len(ut)):                  # "english maggi goreng ayam" (Bistro T85): a word in front
            if start and ut[start - 1] in menu_words:  # that is no menu word is only noise
                break
            for n in range(len(ut) - start, 1, -1):
                name = " ".join(ut[start:start + n])
                if name in MENU and "staff" not in name:
                    best = name
                    break
            if best:
                break
        n = len(best.split()) if best else 0
        if not best or best in chosen or not any(toks[i:i + n] == best.split() for i in range(len(toks))):
            continue
        rest = ut[start + n:]
        if any(w not in _PLAIN_REQUESTS and not w.isdigit() and w not in _NUM for w in rest):
            continue                                  # "nasi ayam penyet": a dish we do not have, not Nasi Ayam
        print(f"[Brain] '{best}' was said word for word but the AI set it aside: written")
        at = next(i + n for i in range(len(toks)) if toks[i:i + n] == best.split())
        new = {"op": "add", "item": best, "qty": _number(toks[at:at + 1]) or 1,      # "roti nancy dua" (Bistro T44, 25 Dec)
               "notes": [w for w in rest if w in _PLAIN_REQUESTS]}
        on_order = {_key(o.get("name")) for o in order or []}
        added = {_key(x.get("item")) for x in ops if x.get("op") == "add"}
        stray = [o for o in ops if o.get("op") == "note" and _key(o.get("item")) not in on_order | added]
        for o in stray:                               # its request, put by the AI on a dish nobody ordered
            print(f"[Brain] the note {o.get('notes')} meant for '{o.get('item')}' goes on '{best}'")
            new["notes"] += [x for x in o.get("notes") or [] if x not in new["notes"]]
        ops = [o for o in ops if not any(o is x for x in stray)] + [new]
        chosen.add(best)
        data["unmatched"] = [x for x in data.get("unmatched") or [] if hearing.fix(str(x)).lower().replace("maggie", "maggi") != u]
        data["noise"] = [x for x in data.get("noise") or [] if hearing.fix(str(x)).lower().replace("maggie", "maggi") != u]
    data["ops"] = ops
    return data


def one_more_of_the_last(data, speech, order):
    """"satu lagi" / "lagi dua" / "tambah satu": nothing named, so it is more of the last thing on the order, the
    same way it was ordered (a bungkus one stays bungkus) - never the drink Aisha just suggested."""
    toks = hearing.words(speech)
    if not order or not toks or not set(toks) & {"lagi", "tambah", "another", "more", "add"}:
        return data
    if any(t not in _FILLER and t not in _WORD_NUM and not t.isdigit() for t in toks):
        return data
    n = _number(toks)
    if n is None:
        return data                                   # "lagi" alone: nothing to add (see no_copy_of_the_order)
    last = order[-1]
    key = _key(last.get("name"))
    if not key:
        return data
    print(f"[Brain] '{speech}': {n} more of '{key}'")
    data["ops"] = [{"op": "add", "item": key, "qty": n, "notes": list(last.get("modifiers") or [])}]
    if last.get("said"):
        data["ops"][0]["said"] = last["said"]         # one more "Nasi Kandar Ayam" stays on that line
    data["intent"], data["answer_to_aisha"] = "order", None
    return data


def _segment_note(words, key):
    text = " ".join(words)
    if DINE_IN.search(text) and not _away([text]):
        return here_note(key)
    if _away([text]):
        return "bungkus"
    return text


def one_of_each_way(data, speech):
    """"dua teh tarik, satu bungkus satu minum sini" / "teh tarik satu kurang gula satu kaw": the same drink said
    with a count for each way it is wanted is one line per way, never one line with every note on it."""
    toks = hearing.as_menu_words(hearing.words(speech))
    names = [y for y in hearing.said_items(speech) if y in MENU]
    spans = _spans(toks, names)
    ops = data.get("ops") or []
    counted_in_front = []                             # per item: is the number just before it its own count?
    for k, (start, end, x) in enumerate(spans):
        stop = spans[k + 1][0] if k + 1 < len(spans) else len(toks)
        after = toks[end:stop]
        # "roti canai dua, teh tarik satu bungkus": that "dua" is the roti canai's count (said after it, as the
        # customer says every count in this sentence), never "two teh tarik, one of them bungkus".
        mine_in_front = bool(start and toks[start - 1] in _WORD_NUM
                             and not (k and spans[k - 1][1] == start - 1 and not counted_in_front[k - 1]))
        counted_in_front.append(mine_in_front)
        total = _WORD_NUM.get(toks[start - 1]) if mine_in_front else None
        segs = []                                     # [(count, [words])], each started by a number word
        for t in after:
            if t in _WORD_NUM:
                segs.append((_WORD_NUM[t], []))
            elif segs:
                segs[-1][1].append(t)
            elif t not in _FILLER:
                segs = []
                break
        if segs and set(segs[0][1]) <= _COUNTERS and total is None:
            total = segs.pop(0)[0]                    # "teh tarik dua, satu kurang manis" / "roti dua keping, satu banjir"
        wanted = [(n, w) for n, w in segs if w]
        if not wanted or len(wanted) != len(segs):
            continue
        if not all(_segment_note(w, x) in ("bungkus", "minum sini", "makan sini")
                   or set(w) & (hearing._INSTRUCTION - _WORD_NUM.keys()) for _, w in wanted):
            continue                                  # "satu dengan lima ais": another item, not a way to have it
        got = sum(n for n, _ in wanted)
        if len(wanted) < 2 and not (total and got < total):
            continue
        if total and got > total:
            continue
        mine = [o for o in ops if o.get("op") in ("add", "note") and _key(o.get("item")) == x]
        if not mine:
            continue
        lines = [{"op": "add", "item": x, "qty": n, "notes": [_segment_note(w, x)]} for n, w in wanted]
        if total and got < total:
            lines.insert(0, {"op": "add", "item": x, "qty": total - got, "notes": []})
        print(f"[Brain] '{x}' wanted {[(l['qty'], l['notes']) for l in lines]}: one line each")
        at = ops.index(mine[0])
        for o in mine:
            ops.remove(o)
        ops[at:at] = lines
        note = str(data.get("order_note") or "")
        if note and set(hearing.words(note)) <= set(after) | _FILLER | set(_WORD_NUM):
            data["order_note"] = None                 # it was these very words
    data["ops"] = ops
    return data


def no_note_from_another_dish(data, speech):
    """"telur separuh masak satu roti pisang satu": the AI wrote "telur separuh" on the Roti Pisang as well as
    ordering the egg. A note that starts with the word of another dish ordered in the same sentence belongs to
    that dish - when it was said before this dish's own name, or its words were said only once - and is taken
    off. "roti canai telur separuh dengan telur separuh masak" keeps it: it was said twice."""
    adds = [o for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item")) and o.get("notes")]
    if not adds:
        return data
    toks = hearing.as_menu_words(hearing.words(speech))
    others = [_key(o.get("item")) for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item"))]
    firsts = {k.split()[0] for k in others}

    def at(words):
        return [i for i in range(len(toks) - len(words) + 1) if words and toks[i:i + len(words)] == words]

    for o in adds:
        key = _key(o.get("item"))
        mine = at(key.split())
        if not mine:
            continue
        keep = []
        for n in o.get("notes") or []:
            w = hearing.as_menu_words(hearing.words(n))
            where = at(w)
            twin = [k for k in others if k != key and k.split()[0] == (w[0] if w else None)]
            only_once = len(where) == 1 and twin and not any(
                not (where[0] <= j < where[0] + len(w)) for k in twin for j in at(k.split()))
            if where and twin and (all(i + len(w) <= mine[0] for i in where) or only_once):
                print(f"[Brain] '{n}' was said for another dish, not for '{key}': not written on it")
                continue
            keep.append(n)
        o["notes"] = keep
    return data


_FLAVOURS = {"laici": "lychee", "laichi": "lychee", "lici": "lychee", "lychee": "lychee", "lyci": "lychee",
             "mangga": "mangga", "mango": "mangga", "anggur": "anggur", "grape": "anggur", "strawberi": "strawberi",
             "strawberry": "strawberi", "blueberry": "blueberry", "peach": "peach", "epal": "epal", "apple": "epal",
             "kiwi": "kiwi", "oren": "oren", "orange": "oren", "nanas": "nanas", "tembikai": "tembikai"}


def flavour_not_dropped(data, speech):
    """"teh o ais laici dua" where the shop has no laici drink: the AI dropped "laici" and wrote two plain
    Teh O Ais. A flavour said right after a drink is part of what they want: the menu's drink of that flavour is
    rung if there is one, else Aisha says it is not on the menu - never the plain drink in its place."""
    toks = hearing.as_menu_words(hearing.words(speech))
    keep = []
    for o in data.get("ops") or []:
        key = _key(o.get("item")) if o.get("op") == "add" else None
        if not key:
            keep.append(o)
            continue
        w = key.split()
        flav = None
        for i in range(len(toks) - len(w) + 1):
            if toks[i:i + len(w)] == w:
                j = i + len(w) + (1 if toks[i + len(w):i + len(w) + 1] in (["ais"], ["panas"], ["ice"]) else 0)
                rest = toks[j:]
                if rest and rest[0] in _FLAVOURS and not any(
                        k.split()[0] == rest[0] and rest[:len(k.split())] == k.split() for k in MENU if " " in k) \
                        and not any(_key(x.get("item") or "").startswith(rest[0]) for x in data.get("ops") or []):
                    flav = rest[0]                             # not "teh ais, orange juice": that is its own drink
        if not flav or flav in w or _FLAVOURS[flav] in w:
            keep.append(o)
            continue
        base = [x for x in w if x not in ("ais", "panas")]
        hits = [k for k in MENU if _FLAVOURS[flav] in k.split() and all(x in k.split() for x in w)
                and len(k.split()) == len(w) + 1]                     # "teh o ais" + lychee = "teh o lychee ais"
        if len(hits) != 1:
            hits = [k for k in MENU if _FLAVOURS[flav] in k.split() and all(x in k.split() for x in base)
                    and len(k.split()) == len(base) + 1]
        if len(hits) == 1:
            print(f"[Brain] '{key} {flav}' is the menu's '{hits[0]}'")
            keep.append(dict(o, item=hits[0]))
            continue
        print(f"[Brain] '{key} {flav}' is not on the menu: the plain '{key}' is not rung in its place")
        data.setdefault("unmatched", []).append(f"{key} {flav}")
    data["ops"] = keep
    return data


def part_of_a_line(data, speech, order):
    """"tukar satu jadi bungkus" with two teh tarik ordered: one of them is bungkus, the other stays."""
    toks = hearing.words(speech)
    n = _number(toks)
    text = " ".join(toks)
    if not order or n is None or not (_away([text]) or DINE_IN.search(text)):
        return data
    how = "away" if _away([text]) and not DINE_IN.search(text) else "here"
    ops = data.get("ops") or []
    for o in list(ops):
        key = _key(o.get("with") if o.get("op") == "replace" else o.get("item"))
        if o.get("op") not in ("note", "replace") or not key or (o.get("op") == "replace" and _key(o.get("item")) != key):
            continue
        lines = [l for l in order if str(l.get("name", "")).lower() == key]
        if len(lines) != 1 or int(lines[0].get("qty") or 1) <= n:
            continue
        note = "bungkus" if how == "away" else here_note(key)
        q = int(lines[0].get("qty") or 1)
        print(f"[Brain] {n} of the {q} '{key}' is {note}: the rest stays as it is")
        at = ops.index(o)
        ops[at:at + 1] = [{"op": "set_qty", "item": key, "qty": q - n},
                          {"op": "add", "item": key, "qty": n, "notes": list(lines[0].get("modifiers") or []) + [note]}]
    data["ops"] = ops
    return data


def no_jumbo_here(data, speech=""):
    """"teh o ais jumbo" where this shop sells no jumbo: not written as a normal drink with a "jumbo" note at the
    normal price, nor with "jumbo" quietly dropped - Aisha says the jumbo is not on the menu (once)."""
    if any("jumbo" in k for k in MENU):
        return data
    un = data.setdefault("unmatched", [])
    for o in data.get("ops") or []:
        key = _key(o.get("item"))
        if o.get("op") == "add" and key and any("jumbo" in str(n).lower() for n in o.get("notes") or []):
            o["notes"] = [n for n in o["notes"] if "jumbo" not in str(n).lower()]
            if f"{key} jumbo" not in un:
                un.append(f"{key} jumbo")
            print(f"[Brain] no jumbo at this shop: '{key} jumbo' is not on the menu")
    toks = hearing.as_menu_words(hearing.words(speech))
    if "jumbo" in toks and not any("jumbo" in str(u).lower() for u in un):
        at = toks.index("jumbo")
        drinks = [(_key(o.get("item")), o) for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item"))]
        before = [k for k, _ in drinks if any(toks[j:j + len(k.split())] == k.split() for j in range(0, at))]
        name = before[-1] if before else (drinks[-1][0] if drinks else None)
        if name:
            un.append(f"{name} jumbo")
            data["ops"] = [o for o in data.get("ops") or [] if not (o.get("op") == "add" and _key(o.get("item")) == name)]
            print(f"[Brain] no jumbo at this shop: '{name} jumbo' is not on the menu (no normal one in its place)")
    if any("jumbo" in str(u).lower() for u in un):
        data["noise"] = [n for n in data.get("noise") or [] if "jumbo" not in str(n).lower()]
    data["unmatched"] = [u for i, u in enumerate(un) if u not in un[:i]]
    return data


def asing_kept(data, speech):
    """"kuah kari asing": the AI wrote "kuah kari" and left out "asing" - the kuah on the side, which changes how the
    plate is served. When "asing" was said and no note has it, it goes on the note about kuah (or the dish it followed)."""
    toks = hearing.words(speech)
    if not set(toks) & {"asing", "asingkan"}:
        return data
    item_ops = [o for o in data.get("ops") or [] if o.get("op") in ("add", "note", "set_qty", "replace")]
    if not item_ops or any("asing" in str(n).lower() for o in item_ops for n in o.get("notes") or []):
        return data
    for o in item_ops:
        notes = list(o.get("notes") or [])
        for i, n in enumerate(notes):
            if "kuah" in str(n).lower():
                notes[i] = f"{n} asing"
                o["notes"] = notes
                print(f"[Brain] 'asing' was said: '{notes[i]}'")
                return data
    o = item_ops[-1]
    o["notes"] = list(o.get("notes") or []) + ["kuah asing" if "kuah" in toks else "asing"]
    print(f"[Brain] 'asing' was said: written on '{o.get('item')}'")
    return data


def no_swapped_word(data, speech):
    """"ikan bakar" written as Ikan Goreng with the note "bakar": a dish the menu does not have, made from one that it
    does by swapping a word, is not on the menu - the customer would get something else."""
    toks = hearing.as_menu_words(hearing.words(speech))
    keep = []
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        swapped = None
        if x and len(x.split()) >= 2:
            for n in o.get("notes") or []:
                nw = hearing.words(str(n))
                if len(nw) != 1 or nw[0] in x.split():
                    continue
                for i in range(len(x.split())):
                    if x.split()[i] in toks:
                        continue                      # that word of the dish was said: nothing was swapped
                    said = x.split()[:i] + nw + x.split()[i + 1:]
                    if " ".join(said) not in MENU and any(toks[j:j + len(said)] == said for j in range(len(toks))):
                        swapped = " ".join(said)
        if swapped:
            print(f"[Brain] '{swapped}' was said, not '{x}': not on the menu")
            if swapped not in data.setdefault("unmatched", []):
                data["unmatched"].append(swapped)
            continue
        keep.append(o)
    data["ops"] = keep
    return data


_HOW = {"pedas", "kurang", "lebih", "sikit", "tak", "nak", "tidak", "mahu", "no", "extra", "garing", "basah", "lembik",
        "banjir", "kosong", "kering", "sayur", "bawang", "cili", "kuah", "asing", "manis", "gula", "masin", "telur",
        "keju", "cheese", "double", "letak", "tambah", "atas", "dengan", "sambal", "kicap", "masak", "separuh",
        "setengah", "rangup", "panas", "suam", "jangan", "mangkuk", "cutting", "kaw"}


def dish_with_a_request(data, speech):
    """"maggi goreng pedas" or "nasi goreng kampung telur mata" reported as not on the menu (Bistro T88, 19 Dec):
    the customer said a real dish, then how they want it or something to go with it. A not-on-the-menu phrase
    that starts with a dish the customer did say is that dish - with the rest as its request, or, when the rest is
    itself on the menu ("telur mata"), with that item too."""
    toks = hearing.as_menu_words(hearing.words(speech))
    said = " " + " ".join(toks) + " "
    added = {_key(o.get("item")) for o in data.get("ops") or [] if o.get("op") == "add"}
    keep = []
    for u in data.get("unmatched") or []:
        w = [x for x in hearing.as_menu_words(hearing.words(str(u))) if x not in hearing.NUMBER_WORDS and not x.isdigit()]
        if "kandar" in w:
            keep.append(u)
            continue
        cut = next((n for n in range(len(w) - 1, 1, -1) if " ".join(w[:n]) in MENU
                    and f" {' '.join(w[:n])} " in said), None)
        if not cut:
            keep.append(u)
            continue
        name, rest = " ".join(w[:cut]), w[cut:]
        other = " ".join(x for x in rest if x not in ("tambah", "dengan", "letak", "atas"))
        if other in MENU and other != name:
            print(f"[Brain] '{u}' is '{name}' and '{other}'")
            new = [{"op": "add", "item": name, "qty": 1, "notes": []}, {"op": "add", "item": other, "qty": 1, "notes": []}]
        elif all(x in _HOW or x in _SPREADS for x in rest):
            # "roti bakar kaya", "roti bakar planta" (22 Dec): the spread is how they want it. Every word said
            # after the dish about it goes to the kitchen ("tak nak kaya planta saja").
            after = said.split(f" {name} ", 1)[1].split()
            after = [x for x in after if x not in hearing.NUMBER_WORDS and not x.isdigit()]
            note = " ".join(after) if after and all(x in _HOW or x in _SPREADS or x in ("saja", "sahaja", "je", "jer")
                                                    for x in after) else " ".join(rest)
            print(f"[Brain] '{u}' is '{name}' with '{note}'")
            new = [{"op": "add", "item": name, "qty": 1, "notes": [note]}]
        else:
            keep.append(u)
            continue
        data.setdefault("ops", []).extend(o for o in new if o["item"] not in added)
        added |= {o["item"] for o in new}
    data["unmatched"] = keep
    return data


def requests_left_out(data, speech):
    """"Roti sardin bawang cili telur boleh" (Bistro T78, 19 Dec): the AI wrote Roti Sardin and dropped
    "bawang cili telur". When one dish is ordered and the words said after it are all about how to make it,
    they are written on it - every word the customer says about the food goes to the kitchen."""
    ops = data.get("ops") or []
    if len(ops) != 1 or ops[0].get("op") != "add" or ops[0].get("notes") or data.get("unmatched"):
        return data
    key = _key(ops[0].get("item"))
    toks = hearing.as_menu_words(hearing.words(speech))
    w = (key or "").split()
    at = next((i for i in range(len(toks) - len(w) + 1) if w and toks[i:i + len(w)] == w), None)
    if at is None:
        return data
    rest = [t for t in toks[at + len(w):] if t not in hearing.NUMBER_WORDS and not t.isdigit()]
    while rest and rest[-1] in ("boleh", "ya", "tak", "please", "pls", "je", "jer", "lah", "la"):
        rest.pop()
    if rest and all(t in _HOW for t in rest) and set(rest) - {"dengan", "tambah", "nak", "tak", "letak"} \
            and not set(rest) & {"panas", "suam"} \
            and " ".join([key] + rest) not in MENU:
        print(f"[Brain] '{' '.join(rest)}' was said for '{key}' and left out: written on it")
        ops[0]["notes"] = [" ".join(rest)]
    return data


_CANCEL_ALL = re.compile(r"\b(?:tak|tidak|x)\s+jadi\s+(?:nak\s+)?(?:order|oder|pesan|makan|beli)\b"
                         r"|\b(?:cancel|batal|batalkan)\s+(?:semua|all|order|pesanan)\b|\bcancel\s+all\b", re.I)


def cancel_the_whole_order(data, speech, order):
    """"tak apalah terima kasih tak jadi order lah bye" (Bistro T35, 19 Dec): Aisha read the order back and asked
    "betul ke?" - one "okey" would have sent it to the kitchen. Not ordering after all, with no dish named,
    clears the order; it is never read back for a yes."""
    if not order or not _CANCEL_ALL.search(" ".join(hearing.words(speech))) or hearing.said_items(speech) \
            or any(o.get("op") in ("add", "replace", "set_qty") for o in data.get("ops") or []):
        return data
    print("[Brain] not ordering after all: the order is cleared, not read back")
    data["ops"] = [{"op": "clear"}]
    data["intent"] = "order"
    data["answer_to_aisha"] = None
    return data


def side_asked_for_is_an_item(data, speech):
    """"Maggi goreng pedas tambah telur dadar satu" (Bistro T88, 19 Dec): the AI wrote "tambah telur dadar satu" as
    a note on the Maggi, so the egg was never on the bill. A note "tambah <something on the menu>" is that item.
    And "tak nak sayur" written on a fried egg belongs to the dish it was ordered with."""
    ops = data.get("ops") or []
    new = []
    for o in ops:
        if o.get("op") != "add" or not o.get("notes"):
            continue
        keep = []
        for n in o["notes"]:
            w = hearing.as_menu_words(hearing.words(n))
            if len(w) >= 2 and w[0] == "tambah":
                rest = [x for x in w[1:] if x not in hearing.NUMBER_WORDS and not x.isdigit()]
                name = " ".join(rest)
                if name in MENU and name != _key(o.get("item")) and name not in ("nasi", "nasi tambah"):
                    print(f"[Brain] '{n}' on '{o.get('item')}' is an item: {name}")
                    new.append({"op": "add", "item": name, "qty": _number(w[1:]) or 1, "notes": []})
                    continue
            keep.append(n)
        o["notes"] = keep
    dishes = [o for o in ops if o.get("op") == "add" and not str(_key(o.get("item")) or "").startswith("telur")]
    for o in ops:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if x and x.startswith("telur") and len(dishes) == 1:
            veg = [n for n in o.get("notes") or [] if "sayur" in n.split()]
            if veg:
                print(f"[Brain] '{veg[0]}' is for '{dishes[0]['item']}', not the egg")
                o["notes"] = [n for n in o["notes"] if n not in veg]
                dishes[0]["notes"] = list(dishes[0].get("notes") or []) + [n for n in veg if n not in (dishes[0].get("notes") or [])]
    have = {_key(o.get("item")) for o in ops if o.get("op") == "add"}
    data["ops"] = ops + [o for o in new if o["item"] not in have]
    return data


_NOT_HERE = re.compile(
    r"\b(?:tak|belum|tidak|x)\s+(?:sampai|datang|siap)\b"
    r"|\b(?:order|pesan|pesanan|oder)\b.*\btadi\b.*\bmana\b|\btadi\b.*\b(?:order|pesan|oder)\b.*\bmana\b"
    r"|\bmana\s+(?:order|pesanan|makanan|minuman|air)\s+(?:aku|saya|kami)\b"
    r"|\blambat(?:nya)?\s+(?:sangat|gila|betul|nya)?\s*(?:order|pesanan|makanan|minuman|air)?\b.*\b(?:sampai|datang)\b"
    r"|\bkesampai\b", re.I)
WAITING_SENT = ("Maaf tunggu lama ya. Pesanan awak dah masuk dapur dan sedang disediakan. "
                "Kalau lama sangat, boleh panggil staf kami.")
WAITING_UNSENT = "Pesanan awak belum dihantar lagi. Sebut 'confirm' untuk hantar ke dapur."


_HALF_A_NOTE = {"kurang", "lebih", "extra", "ekstra", "tak", "tanpa", "no", "less", "more", "banyak", "sikit"}


def notes_split_apart(data, speech):
    """"kurang manis ais kosong" (Sek 6 T18, 21 Dec): the AI wrote the notes "kurang" and "manis" apart, and the
    kitchen read "kurang, manis". Notes said together as one phrase are kept as one note."""
    said = " " + " ".join(hearing.words(speech)) + " "
    for op in data.get("ops") or []:
        notes = op.get("notes")
        if not isinstance(notes, list) or len(notes) < 2:
            continue
        out = []
        for n in notes:
            n = str(n)
            if out and (out[-1].strip().lower() in _HALF_A_NOTE or n.strip().lower() == "potong") and " " not in n.strip() \
                    and " " + out[-1].lower() + " " + n.lower() + " " in said:
                out[-1] = out[-1] + " " + n
            else:
                out.append(n)
        # "tak nak kaya planta saja" and "tak kaya" (Bistro T16, 22 Dec): a note that only repeats words of a
        # longer note on the same line is said once
        ws = [set(hearing.words(n)) for n in out]
        op["notes"] = [n for i, n in enumerate(out)
                       if not (ws[i] and any(j != i and ws[i] < ws[j] and len(ws[i]) > 1 for j in range(len(out))))]
    return data


_JOSS_WORDS = {"tambah", "lagi", "extras", "extra", "ekstra", "estra", "jones", "jus", "joss", "jos", "joes", "estrajus", "extrajus"}


def drink_name_as_a_note(data):
    """"extra jones mangga tak nak susu" (Bistro T88, 22 Dec): the kitchen got Extra Joss Mangga with the note
    "extra jones" - the drink's own name, misheard. A note that is only the name of an Extra Joss is dropped."""
    for op in data.get("ops") or []:
        if not str(op.get("item") or "").lower().startswith("extra joss") or not isinstance(op.get("notes"), list):
            continue
        keep = [n for n in op["notes"] if not set(hearing.words(n)) <= _JOSS_WORDS]
        if keep != op["notes"]:
            print(f"[Brain] '{op['item']}': its own name was written as a note: dropped")
            op["notes"] = keep
    return data


_SPREADS = {"planta", "butter", "kaya", "mentega", "marjerin", "margarine", "jem", "jam", "madu", "srikaya"}


def request_said_alone(data, speech):
    """"roti bakar 1 ... mahu plantas" (Bistro T01, 22 Dec): "plantas" was told it is not on the menu and the
    request was lost. With one bread ordered, a left-over phrase that is a spread for it is its note."""
    ops = [o for o in data.get("ops") or [] if o.get("op") == "add"]
    left = [(k, u) for k in ("unmatched", "noise", "_unheard") for u in data.get(k) or [] if u]
    if len(ops) != 1 or not left:
        return data
    for k, u in left:
        w = [t for t in hearing.words(hearing.fix(u)) if t not in ("mahu", "nak", "saja", "sahaja", "je", "jer", "sejak")]
        if w and set(w) & _SPREADS and all(t in _SPREADS or t in _HOW for t in w) and " ".join(w) not in MENU \
                and MENU.get(_key(ops[0].get("item")) or "", {}).get("category") == "bread":
            print(f"[Brain] '{u}' is a request for '{ops[0].get('item')}': written on it")
            ops[0]["notes"] = list(ops[0].get("notes") or []) + [" ".join(w)]
            data[k] = [x for x in data[k] if x != u]
    return data


def where_is_my_order(data, speech, order):
    """"tadi aku order air kosong dua, mana?" (Bistro T29, 20 Dec): Aisha answered with the price of air
    kosong, twice. A customer asking where their order is gets told it is in the kitchen - or, when it was never
    sent, how to send it. Nothing is added to the order for it."""
    if not _NOT_HERE.search(" ".join(hearing.words(speech))):
        return data
    if any(o.get("op") == "add" and not str(o.get("item") or "").strip() == "" for o in data.get("ops") or []) \
            and data.get("intent") not in ("question", "other", "unclear", None):
        return data
    print("[Brain] the customer asks where their order is")
    data.update(ops=[], unmatched=[], intent="question", answer=WAITING_UNSENT if order else WAITING_SENT)
    return data


_WANTS_MENU = re.compile(
    r"\b(?:nak|boleh|minta|mintak|bagi|bagilah|bawa|bawakan|tengok|lihat|tunjuk|ada|mana|hantar)\b(?:\s+(?:tengok|lihat|bagi|kad|buku))?\s+menu\b"
    r"|\bmenu\s+(?:mana|ada|apa\s+(?:yang\s+)?ada)\b|\bmana\s+menu\b"
    r"|\b(?:provide|give|show|see|have|get|need|want|bring)\b(?:\s+(?:me|us|a|the|your|to|see)){0,3}\s+menu\b", re.I)   # "provide me a menu"
_PROMISES_MENU = re.compile(r"\b(?:hantar|bawa|bawakan|bagi|beri|tunjuk)(?:kan)?\b.{0,20}\bmenu\b|\bmenu (?:fizikal|penuh)\b", re.I)
_WANTS_TO_PAY = re.compile(r"\b(?:bayar|bayaran|payment|bil|bill)\b", re.I)
MENU_ANSWER = "Untuk tengok menu, boleh minta dengan staf kami ya. Kalau dah tahu nak apa, sebut je nama makanan atau minuman."
PAY_ANSWER = "Bayar di kaunter ya. Kalau perlu bantuan, panggil je staf kami."

_CALLS_STAFF = re.compile(r"(?:(?:tolong|boleh|nak)\s+)?(?:panggil|panggilkan|call)\s+(?:staf|staff|waiter|pekerja|orang)(?:\s+(?:sini|datang|boleh|tak|please))*", re.I)
STAFF_ANSWER = "Saya tak boleh panggil staf dari sini. Boleh angkat tangan pada staf kami ya."


def menu_and_paying(data, speech):
    """"nak tengok menu" was promised "saya hantar menu penuh ke meja" (Bistro T72, 23 Dec) and "ada menu ke" was told
    how to order (Signature T41): Aisha cannot bring anything. "nak bayar" was ignored, then told "boleh bayar dekat
    sini, tunai atau kad" (Signature T25): the AI made that up. Both get one fixed, true answer."""
    if data.get("ops") or data.get("unmatched"):
        return data
    said = " ".join(hearing.words(speech))
    only_menu = re.fullmatch(r"(?:(?:helo|hello|hai|hi|aisyah|aisha)\s+)*(?:(?:tunjuk|tunjukkan|tengok)\s+)?(?:menu\s*)+|(?:tunjuk|tunjukkan)\s+(?:minum|minuman|makanan)", said)
    if _WANTS_TO_PAY.search(said) and said not in ("bil", "bill"):      # "bil" alone may be half of "bihun"
        answer = PAY_ANSWER
    elif _CALLS_STAFF.fullmatch(said):                # "panggil staff" (Bistro T84, 28 Dec) was ignored
        answer = STAFF_ANSWER
    elif only_menu or _PROMISES_MENU.search(str(data.get("answer") or "")) or (
            _WANTS_MENU.search(said) and not re.search(r"\bmenu\s+(?:yang|lain|special|best|baru)\b", said)):
        answer = MENU_ANSWER
    else:
        return data
    print(f"[Brain] '{speech}': a fixed answer about the menu or paying")
    data.update(intent="question", answer=answer, noise=[])
    return data


def asking_is_not_a_dish(data):
    """"Teh ais satu mummy nak air apa" (Bistro T83, 24 Dec): "air apa tak ada dalam menu". People asking each other
    what to have are not naming a dish."""
    ask = {"apa", "air", "nak", "makan", "minum", "makanan", "minuman", "mana", "yang", "satu"}
    if data.get("unmatched"):
        data["unmatched"] = [u for u in data["unmatched"]
                             if not ("apa" in hearing.words(str(u)) and set(hearing.words(str(u))) <= ask)]
    return data


def teh_panas(data):
    """"teh panas" was told "tak ada dalam menu" (Sek 6 T32, 24 Dec). Where the shop sells a plain Teh it is that one;
    where it does not, Aisha asks which hot tea: she does not guess, and never says there is none."""
    left = [u for u in data.get("unmatched") or [] if " ".join(hearing.as_menu_words(hearing.words(str(u)))) == "teh panas"]
    if not left or "teh panas" in MENU:
        return data
    if "teh" in MENU:
        data["ops"] = list(data.get("ops") or []) + [{"op": "add", "item": "teh", "qty": 1, "notes": ["panas"]}]
        data["intent"] = "order"
    elif not data.get("ops") and "teh tarik" in MENU and "teh o" in MENU:
        data["intent"], data["answer"] = "question", "Teh panas ada Teh Tarik dan Teh O. Nak yang mana?"
    else:
        return data
    print("[Brain] 'teh panas' is a drink we have")
    data["unmatched"] = [u for u in data["unmatched"] if u not in left]
    return data


def this_not_that(data, speech, order):
    """"nescafe bukan coffee" (Signature T25, 24 Dec), said when Aisha wrote Kopi Tarik, was told "nescafe bukan coffee
    tak ada dalam menu". The one line that was wrong is changed for the one they named."""
    m = re.fullmatch(r"(.+?)\s+bukan\s+(.+)", " ".join(hearing.as_menu_words(hearing.words(speech))))
    if not m or data.get("ops") or m.group(1) not in MENU:
        return data
    wrong = set(m.group(2).split())
    lines = [o for o in order or [] if wrong <= set(hearing.as_menu_words(hearing.words(str(o.get("name", "")))))]
    if len(lines) != 1:
        return data
    print(f"[Brain] '{speech}': {lines[0]['name']} was wrong, it is {m.group(1)}")
    data.update(ops=[{"op": "remove", "item": lines[0]["name"].lower()},
                     {"op": "add", "item": m.group(1), "qty": lines[0].get("qty") or 1, "notes": []}],
                unmatched=[], noise=[], intent="order", answer=None)
    return data


def note_meant_for_the_other_drink(data, speech):
    """"kurang manis teh o ais limau kurang manis satu lagi" (Bistro T62, 24 Dec): the new Teh O Limau Ais got its
    note, and so did the Teh O Ais "kosong" already ordered - the kitchen read "kosong, kurang manis"."""
    ops = data.get("ops") or []
    said = " ".join(hearing.words(speech))
    if re.search(r"\b(?:semua|dua-dua|dua dua|jugak?|pun)\b", said):
        return data
    adds = [o for o in ops if o.get("op") == "add"]

    def same_words(o):
        name, notes = set(str(o.get("item") or "").lower().split()), set(o.get("notes") or [])
        return notes and any(name < set(str(a.get("item") or "").lower().split()) and notes <= set(a.get("notes") or [])
                             for a in adds)
    keep = [o for o in ops if not (o.get("op") == "note" and same_words(o))]
    if len(keep) != len(ops):
        print("[Brain] the note was for the drink just ordered, not for the one before it")
        data["ops"] = keep
    return data


def note_that_names_its_dish(data):
    """"ayam ada ayam" (Signature T41, 24 Dec) wrote Nasi Ayam with the note "ada ayam"."""
    for op in data.get("ops") or []:
        if op.get("op") == "add" and isinstance(op.get("notes"), list):
            name = set(str(op.get("item") or "").lower().split())
            op["notes"] = [n for n in op["notes"] if not (
                str(n).lower().startswith("ada ") and set(hearing.words(str(n))) - {"ada"} <= name)]
    return data


def indomie_not_dropped(data, speech):
    """"ais kosong 2 dengan Indomie telur mata satu" (Signature T62, 24 Dec): only the egg was written and the Indomie
    was lost without a word. Aisha says that she missed something."""
    if re.search(r"\bindom(?:ie|ee|i)\b", " ".join(hearing.words(speech))) and data.get("ops") \
            and "indom" not in " ".join(str(o.get("item")) for o in data["ops"]).lower() \
            and "indom" not in str([data.get("unmatched"), data.get("noise")]).lower():
        data["noise"] = list(data.get("noise") or []) + ["indomie"]
    return data


_TABLE_SAID = re.compile(r"^(?:meja|table)(?:\s+(?:nombor|no|number))?\s+\w+$", re.I)


def table_number_is_not_missed(data):
    """"... telur mata satu meja 62" (Bistro T62, 23 Dec): the table was written as a note, and Aisha still asked to
    hear "yang lain tu" again. A table number is not something she missed."""
    if data.get("noise"):
        data["noise"] = [n for n in data["noise"] if not _TABLE_SAID.match(str(n).strip())]
    return data


_TURNS_DOWN_BEST = re.compile(r"\b(?:tak\s*nak|tak\s*mahu|taknak|bukan|jangan)\b.*\b(?:popular|best\s*sell?er|mainstream)\b", re.I)
_SOMETHING_ELSE = re.compile(r"\b(?:nak|ada|bagi|cadang|cadangkan|apa|tengok)\b(?:\s+(?:yang|menu|makanan|benda|apa|lagi)){0,3}\s+lain\b", re.I)
_KNOWS_IT = re.compile(r"\b(?:pun|dah|memang)\s+tahu\b", re.I)
_OTHER_IDEAS = ("nasi goreng kampung", "mee goreng mamak", "nasi goreng ayam", "roti telur", "roti sardin", "tosai masala a",
                "kuey teow goreng", "maggi sup", "nasi lemak")


def something_else_than_the_bestsellers(data, speech, asked=None):
    """Signature T41, 23 Dec: "tak nak yang best seller" got the same bestsellers again and "boleh cakap sekali lagi?",
    then "alah ayam bawang ... maggi goreng tu saya pun tahu, yang lain" was written as an order for the two dishes
    being turned down; the customer cancelled it all. They hear other dishes of this shop, and nothing is written."""
    said = " ".join(hearing.words(speech))
    ops = data.get("ops") or []
    remark = _KNOWS_IT.search(said) and re.search(r"\blain\b", said) and all(o.get("op") == "add" for o in ops)
    if ops and not remark:
        return data
    if not remark and (asked or data.get("intent") in ("done", "order", "thanks")
                       or not (_TURNS_DOWN_BEST.search(said) or _SOMETHING_ELSE.search(said))):
        return data
    ideas = [n for n in _OTHER_IDEAS if n in MENU][:4]
    if not ideas:
        return data
    print(f"[Brain] '{speech}': wants something else than the bestsellers")
    names = [n[:-2].title() if n.endswith(" a") else n.title() for n in ideas]
    data.update(ops=[], unmatched=[], noise=[], intent="question", answer_to_aisha=None,
                answer="Kami ada juga " + ", ".join(names[:-1]) + " dan " + names[-1] + ". Nak yang mana?")
    return data


def order_note_repeats_a_dish(data):
    """"hantarkan air suam" (Bistro T81, 22 Dec): Air Suam was written, and "hantarkan air suam" again as a note for
    the whole order. A note that only says to bring a dish written this turn is no note."""
    note = set(hearing.words(str(data.get("order_note") or ""))) - {"hantar", "hantarkan", "bagi", "bawa", "bawakan", "nak", "saya"}
    if note and any(o.get("op") == "add" and note <= set((_key(o.get("item")) or "").split()) for o in data.get("ops") or []):
        print(f"[Brain] order note '{data['order_note']}' only names the dish: dropped")
        data["order_note"] = None
    return data


def one_dish_said_twice(data, speech):
    """"nescafe tarik nescafe tarik kurang manis" (Signature T36, 24 Dec) was written as two; the customer cancelled,
    said "nescafe tarik kurang manis 1 dy 1", got two again and left. A name said twice running, with no number, is
    one. "ais kosong dengan ais kosong 2" (T62) is two, not three."""
    ops = data.get("ops") or []
    toks = hearing.as_menu_words(hearing.words(speech))
    if any(t in {"lagi", "tambah", "another", "more", "extra"} for t in toks):
        return data
    for o in [o for o in ops if o.get("op") == "add"]:
        w = (_key(o.get("item")) or "").split()
        if not w or o not in ops:
            continue
        at = [i for i in range(len(toks) - len(w) + 1) if toks[i:i + len(w)] == w]
        same = [x for x in ops if x.get("op") == "add" and (_key(x.get("item")) or "").split() == w]
        nums = [n for n in (_number([t]) for t in toks) if n]
        if len(same) == 1 and int(o.get("qty") or 1) == 2:
            running = len(at) == 2 and at[1] == at[0] + len(w)
            if (running and not nums) or (len(at) == 1 and nums == [1, 1] and len(ops) == 1):
                print(f"[Brain] '{speech}': '{o.get('item')}' said twice over is one")
                o["qty"] = 1
        elif len(same) == 2 and len(at) == 2 and at[1] - at[0] - len(w) <= 1 \
                and set(toks[at[0] + len(w):at[1]]) <= {"dengan", "dan", "eh"} \
                and int(same[0].get("qty") or 1) == 1 and int(same[1].get("qty") or 1) >= 2 \
                and not clean_notes(same[0].get("notes")) and not clean_notes(same[1].get("notes")):
            print(f"[Brain] '{speech}': '{o.get('item')}' said twice, the number is {same[1].get('qty')}")
            ops = [x for x in ops if x is not same[0]]
    data["ops"] = ops
    return data


_KOSONG_FIRST = re.compile(r"^kosong\s+(\S+)\s+(?!lagi\b)(.+)$", re.I)


def kosong_cut_off_at_the_start(data, speech, order):
    """"[ais] kosong dua maggi goreng ..." (Signature T62, 24 Dec): the phone missed the first word, and the AI wrote
    two Maggi Goreng "kosong". The number belongs to the ais kosong, which is written unless it is already there."""
    toks = hearing.as_menu_words(hearing.words(speech))
    m = _KOSONG_FIRST.match(" ".join(toks))
    n = _number([m.group(1)]) if m else None
    if not n:
        return data
    rest = m.group(2).split()
    for o in data.get("ops") or []:
        w = (_key(o.get("item")) or "").split() if o.get("op") == "add" else []
        if w and rest[:len(w)] == w and int(o.get("qty") or 1) == n and "kosong" not in w:
            after = _number(rest[len(w):len(w) + 1])
            print(f"[Brain] '{speech}': 'kosong {m.group(1)}' is not about {o.get('item')}")
            o["qty"] = after or 1
            o["notes"] = [x for x in clean_notes(o.get("notes")) if x != "kosong"]
            there = {str(l.get("name", "")).lower() for l in order or []} | {_key(x.get("item")) for x in data["ops"]}
            if not there & {"ais kosong", "air kosong"} and "ais kosong" in MENU:
                data["ops"].insert(0, {"op": "add", "item": "ais kosong", "qty": n, "notes": []})
            break
    return data


_MEATS = ("kambing", "daging", "ayam", "ikan")
_ALONE = {"plate", "plates", "pinggan", "piring", "carte", "asing", "lauk"}       # said of a dish served without rice
_PLATE_NOTE = re.compile(r"^(?:(?:satu|dua|tiga|empat|lima|1|2|3|4|5|one|two)\s+)?(?:plates?|(?:se)?pinggan|(?:se)?piring|ala carte|lauk)$", re.I)
_WITH_IT = {"nasi", "briyani", "biriyani", "murtabak", "mee", "maggi", "bihun", "kuey", "teow", "indomee", "roti", "naan", "sup",
            "tomyam", "kuah", "kari", "rojak", "telur", "hati", "burger", "tak", "tanpa", "bukan", "jangan"}


def alone_dishes(meat):
    """The shop's dishes of this meat that come on their own, the most ordered first."""
    out = [k for k, m in MENU.items() if m.get("category") == "lauk" and any(w.startswith(meat) for w in k.split())
           and not set(re.split(r"[ _]", k)) & (_WITH_IT - {"kari"}) and not re.search(r"staff|1pc|1 ?biji|^nsi|nasi|putu|kailan", k)]
    return sorted(out, key=lambda k: -(MENU[k].get("popularity") or 0))


def _names(names, prices=False):
    shown = [n.title() + (f" RM{MENU[n]['price']:.2f}" if prices else "") for n in names]
    if len(shown) == 1 or len(shown) > 3:
        return ", ".join(shown)
    return ", ".join(shown[:-1]) + " dan " + shown[-1]


def meat_on_its_own(data, speech, asked=None):
    """"kambing satu plate berapa ringgit" (Bistro T14, 25 Dec) was answered with the price of Murtabak Kambing, and
    "kambing asing" was "tak ada dalam menu". A meat asked for alone is one of the shop's own lauk: written when there
    is one, asked about by name when there are more. Never a guess, and never rice or murtabak."""
    toks = hearing.as_menu_words(hearing.words(speech))
    ops = data.get("ops") or []
    for o in ops:
        if isinstance(o.get("notes"), list):
            o["notes"] = [n for n in o["notes"] if not _PLATE_NOTE.match(str(n).strip())]
    if _PLATE_NOTE.match(str(data.get("order_note") or "").strip()):
        data["order_note"] = None                       # "sepinggan" is one plate, not a request
    chosen = re.match(r"Asked which (\w+) dish, qty (\d+): (.+?)\. ", asked or "")
    if chosen:
        meat, qty, names = chosen.group(1), int(chosen.group(2)), chosen.group(3).split(", ")
        hit = sorted((n for n in names if set(n.split()) - {meat} and set(n.split()) - {meat} <= set(toks)), key=len)
        if hit:
            best, n = hit[-1], _number(toks)
            ops = [o for o in ops if not (o.get("op") == "add" and meat in str(o.get("item")).lower())]
            notes = [x for o in data.get("ops") or [] if o not in ops for x in o.get("notes") or []]
            data.update(ops=ops + [{"op": "add", "item": best, "qty": n or qty, "notes": notes}], intent="order", answer=None,
                        unmatched=[u for u in data.get("unmatched") or [] if not set(hearing.words(str(u))) & set(best.split())])
            return data
    if "kandar" in toks or "kandar" in str(asked or ""):
        return data
    at = next((i for i, t in enumerate(toks) if t in _MEATS and not (i and toks[i - 1] in _WITH_IT)
               and not (i > 1 and toks[i - 1] in ("nak", "mahu") and toks[i - 2] in ("tak", "tidak"))), None)
    if at is None:
        if "cincang" in toks and not any("cincang" in k for k in MENU):
            at = toks.index("cincang")
        else:
            return data
    meat, near = toks[at], toks[max(0, at - 3):at + 4]
    minced = "cincang" in toks[max(0, at - 1):at + 2] and not any("cincang" in k for k in MENU)
    alone = bool(set(near) & _ALONE)
    if not minced:
        # its own full name was said ("daging merah satu plate"), or it is part of another dish
        full = [k for k in MENU if len(k.split()) > 1 and meat in k.split()
                and any(toks[i:i + len(k.split())] == k.split() for i in range(len(toks)))]
        if full:
            best = max(full, key=len)
            if alone and MENU[best].get("category") == "lauk" and data.get("intent") != "question" \
                    and best not in {_key(o.get("item")) for o in ops} \
                    and any(meat in str(u).lower() for u in data.get("unmatched") or []):
                data["unmatched"] = [u for u in data["unmatched"] if meat not in str(u).lower()]
                data["ops"] = ops + [{"op": "add", "item": best, "qty": _number(near) or 1, "notes": []}]
            return data
        if not alone and (meat not in ("kambing", "daging") or set(toks) & (_WITH_IT - {"kari", "telur"})
                          or any(o.get("op") != "add" for o in ops)):
            return data
        if at + 1 < len(toks) and toks[at + 1] in ("bakar", "golek", "salai", "percik", "kuzi", "satay", "sate", "burger"):
            return data                                   # a real dish the shop does not sell
    names = [] if minced else alone_dishes(meat)
    if not minced and not names:
        return data
    price = bool({"berapa", "harga"} & set(toks))
    # whatever the AI made of these words goes; what else was ordered stays
    own = {meat, "cincang"} if minced else {meat}
    keep = [o for o in ops if not (o.get("op") in ("add", "note") and own & set(str(o.get("item")).lower().split()))]
    after = toks[at + 1:at + 3]
    if "asing" in after:
        for o in keep:
            o["notes"] = [n for n in o.get("notes") or [] if n != "asing"]
    for o in keep:
        o["notes"] = [n for n in o.get("notes") or [] if not own & set(hearing.words(str(n)))]
    data["ops"] = keep
    data["unmatched"] = [u for u in data.get("unmatched") or [] if not own & set(hearing.words(str(u)))]
    data["noise"] = [u for u in data.get("noise") or [] if not (own | _ALONE | {"ala"}) & set(hearing.words(str(u)))]
    data["answer"] = None
    if minced:
        name = (toks[at] + " cincang") if toks[at] != "cincang" else (toks[at - 1] + " cincang" if at and toks[at - 1] in _MEATS else "cincang")
        print(f"[Brain] '{speech}': {name} has no price here")
        data["_ask"], data["_ask_text"] = "say", f"Untuk {name}, boleh tanya staf kami ya."
    else:
        i = at
        nums = [_number([t]) for t in toks[max(0, i - 2):i + 4] if _number([t])]
        qty = nums[0] if nums else 1
        if len(names) == 1 and not price:
            print(f"[Brain] '{speech}': {names[0]} is the shop's only {meat} on its own")
            data["ops"] = keep + [{"op": "add", "item": names[0], "qty": qty, "notes": []}]
            data["intent"] = "order"
            return data
        some = names[:4]
        print(f"[Brain] '{speech}': which {meat}? {some}")
        data["_ask"] = "lauk"
        data["_ask_text"] = f"{meat.title()} ada {_names(some, price)}{' dan lain-lain' if len(names) > 4 else ''}. Nak yang mana?"
        data["_ask_ctx"] = f"Asked which {meat} dish, qty {qty}: {', '.join(names)}. They now name one of these."
    data["intent"] = "order" if keep else "question"
    return data


def own_name_is_no_request(data, speech):
    """"daging masak pedas satu plate" wrote Daging Masak Pedas with the note "pedas". On a lauk, words of its own
    name are not a request, unless they were said twice ("daging masak pedas, pedas sikit")."""
    said = hearing.as_menu_words(hearing.words(speech))
    for o in data.get("ops") or []:
        name = _key(o.get("item")) or ""
        if o.get("op") == "add" and isinstance(o.get("notes"), list) and MENU.get(name, {}).get("category") == "lauk":
            o["notes"] = [n for n in o["notes"] if not (
                hearing.words(str(n)) and set(hearing.words(str(n))) <= set(name.split())
                and all(said.count(w) <= 1 for w in hearing.words(str(n))))]
    return data


def food_request_on_a_drink(data):
    """"sambal belacan satu, telur dadar satu, ... " (Sek 6 T27, 24 Dec): the sambal was written on the juice. It goes
    on the food ordered in the same sentence."""
    adds = [o for o in data.get("ops") or [] if o.get("op") == "add"]
    drink = lambda o: str((MENU.get(_key(o.get("item"))) or {}).get("category")) == "drink"
    food = [o for o in adds if _key(o.get("item")) and not drink(o)]
    for o in adds if food else []:
        if not drink(o):
            continue
        wrong = [n for n in clean_notes(o.get("notes")) if set(n.split()) & {"sambal", "belacan", "kuah", "kari", "sayur"}]
        if wrong:
            print(f"[Brain] {wrong} is about food: moved from '{o.get('item')}' to '{food[0].get('item')}'")
            o["notes"] = [n for n in clean_notes(o.get("notes")) if n not in wrong]
            food[0]["notes"] = clean_notes(food[0].get("notes")) + wrong
    return data


def talk_that_is_no_dish(data, speech):
    """"teh ais satu, mummy nak air apa" (Bistro, 24 Dec) got "maaf, air apa tak ada dalam menu": they were asking each
    other. "... semua" was written as a note for the whole order. Neither is said or written."""
    talk = re.compile(r"^(?:.*\s)?(?:air|minum|makan|nak|order)\s+apa$", re.I)
    # "apa-apa sakit hati hai hai" (Bistro T40, 27 Dec) was read back as a dish we do not have
    data["unmatched"] = [u for u in data.get("unmatched") or [] if not (
        len(hearing.words(str(u))) > 2 and set(hearing.words(str(u))) & {"sakit", "apa", "cakap", "kerja"})
        and hearing.words(str(u)) != ["pergi"] and not {"gila", "tayar"} & set(hearing.words(str(u)))]       # "tak mahu pergi" (Signature T54, 28 Dec)
    data["unmatched"] = [u for u in data.get("unmatched") or [] if not talk.match(str(u).strip())
                         and not (str(u).strip().lower() == "air" and re.search(r"\bair\s+apa\b", speech, re.I))]
    if str(data.get("order_note") or "").strip().lower() in {"semua", "semuanya", "satu", "itu", "ini"}:
        data["order_note"] = None
    return data


_EGG_PAIRS = ("telur 1/2 masak", "telur 3/4 masak")       # one of these on the menu is two eggs
_ONE_EGG = ("telur 1/2 masak 1biji", "telur1/2masak1biji")
_EGG_COUNT = re.compile(r"\btelur\b(?:\s+(?:ayam|separuh|setengah|suku|half|tiga|1/2|3/4|masak|boil(?:ed)?))+\s+(\S+)\s+biji\b", re.I)


def eggs_counted_one_by_one(data, speech):
    """"telur separuh masak dua biji" (Signature T27, 24 Dec) was written as two of Telur 1/2 Masak: four eggs, and
    twice the price. The menu's Telur 1/2 Masak is two eggs (one egg is its own item at half the price), so
    "dua biji" is one of it. The dish's own words ("telur separuh") are not a note on it either."""
    eggs = [o for o in data.get("ops") or [] if o.get("op") in ("add", "set_qty") and _key(o.get("item")) in _EGG_PAIRS]
    for o in eggs:
        o["notes"] = [n for n in o.get("notes") or []
                      if not set(hearing.words(str(n))) <= {"telur", "separuh", "setengah", "half", "1/2", "3/4", "masak"}]
    counts = _EGG_COUNT.findall(" ".join(hearing.words(speech)))
    n = _number([counts[0]]) if len(counts) == 1 else None
    if len(eggs) != 1 or not n:
        return data
    o, one = eggs[0], next((k for k in _ONE_EGG if k in MENU), None)
    half = _key(o.get("item")) == _EGG_PAIRS[0]
    if int(o.get("qty") or 1) != n or (n % 2 and not (one and half and o.get("op") == "add")):
        return data
    print(f"[Brain] '{speech}': {n} eggs, and one {o.get('item')} is two eggs")
    if n == 1:
        o["item"] = one
        return data
    o["qty"] = n // 2
    if n in (2, 3) and o.get("op") == "add":
        o["notes"] = o["notes"] + ["2 biji"]
    if n % 2:
        data["ops"].append({"op": "add", "item": one, "qty": 1, "notes": []})
    return data


def ais_or_panas_left_out(data):
    """"air sirap bandung" where the menu has only Sirap Bandung Ais: said without ais or panas, and the menu has the
    drink only one way - that is the drink, not "tak ada dalam menu"."""
    keep = []
    for u in data.get("unmatched") or []:
        w = hearing.as_menu_words(hearing.words(str(u)))
        w = [x for x in w if x not in ("air", "satu", "dua", "tiga")]
        ways = [" ".join(w + [t]) for t in ("ais", "panas")] if len(w) >= 2 and not set(w) & {"ais", "panas"} else []
        found = [y for y in ways if y in MENU]
        if len(found) == 1:
            print(f"[Brain] '{u}' said without ais/panas; the menu has only '{found[0]}'")
            data.setdefault("ops", []).append({"op": "add", "item": found[0], "qty": 1, "notes": []})
            continue
        keep.append(u)
    data["unmatched"] = keep
    for o in data.get("ops") or []:
        o.pop("_kandar", None)
    return data


def nasi_kandar_guess(data, speech, alternatives=None):
    """"si kandok sambal sotong" (nasi kandar, sambal sotong) written as Nasi Ayam: a nasi plate whose own dish
    was never said is not that dish - it is Nasi Putih, with what was said written on it."""
    toks = hearing.as_menu_words(hearing.words(speech))
    if "kandar" not in toks or "nasi putih" not in MENU:
        return data
    heard = _heard_words(speech, alternatives)
    for o in data.get("ops") or []:
        x = _key(o.get("item")) if o.get("op") == "add" else None
        if not x or not x.startswith("nasi ") or x == "nasi putih":
            continue
        own = [w for w in x.split() if w not in ("nasi", "putih", "sayur")]
        if own and not any(w in heard for w in own):
            print(f"[Brain] '{x}' was guessed for a nasi kandar - none of {own} was said: Nasi Putih")
            o["item"] = "nasi putih"
            after = toks[toks.index("kandar") + 1:]
            said = " ".join(w for w in after if w not in _WORD_NUM and w not in _FILLER)
            notes = [n for n in o.get("notes") or [] if all(w in heard for w in hearing.words(str(n)))]
            if said and not any(said in str(n) or str(n) in said for n in notes):
                notes.insert(0, said)
            o["notes"] = notes
    return data


_ORDER_WORDS = {"nak", "bagi", "order", "mahu", "mau", "minta", "kasi", "beri", "want"}


def a_dish_asked_for_is_an_order(data, speech):
    """"Semalam nak roti canai" (selamat malam, nak roti canai) taken as chit-chat: a dish named word for word
    right after "nak / bagi / order", in a sentence with no asking word, is an order."""
    if data.get("ops") or data.get("intent") in ("question", "order", "change") or "?" in str(speech):
        return data
    toks = hearing.as_menu_words(hearing.words(speech))
    if set(toks) & _ASKING:
        return data
    named = [y for y in hearing.said_items(speech) if len(y.split()) >= 2 and y in MENU]
    for y in named:
        n = y.split()
        at = next((i for i in range(len(toks) - len(n) + 1) if toks[i:i + len(n)] == n), None)
        if at and toks[at - 1] in _ORDER_WORDS:
            qty = _number(toks[at + len(n):at + len(n) + 1]) or _number(toks[max(0, at - 2):at - 1]) or 1
            print(f"[Brain] '{y}' was asked for ('{toks[at - 1]} {y}'): written as an order")
            data.setdefault("ops", []).append({"op": "add", "item": y, "qty": qty, "notes": []})
            data["intent"] = "order"
    return data


def a_dish_alone_is_an_order(data, speech, order=None, asked=None):
    """"maggi goreng" said alone while Aisha's offer was waiting (Bistro T85, 20 Dec): the AI took it as a "no"
    to the offer and wrote nothing. A sentence that is only a dish named word for word (with a number or a plain
    request) is an order for that dish - the offer is simply passed over."""
    yes_only = data.get("answer_to_aisha") == "yes" and not data.get("unmatched")
    if data.get("ops") or "?" in str(speech) or data.get("intent") in ("question", "order", "change") and not yes_only:
        return data
    toks = hearing.as_menu_words(hearing.words(hearing.fix(str(speech))))
    named = [y for y in dict.fromkeys(hearing.said_items(speech)) if len(y.split()) >= 2 and y in MENU and "staff" not in y]
    if len(named) != 1:
        return data
    y = named[0]
    n = y.split()
    if yes_only:
        # "teh o limau ais teho limau ais" after "Maksud awak Teh O Limau?" (Bistro T87, 25 Dec) was read as a yes
        # and nothing was written. A dish she did not offer, not yet ordered, is an order; said twice it is one.
        # (while she waits for "betul" a yes with no word of agreement stays noise, as the waiter has it)
        if "betul ke" in str(asked or "").lower() or re.search(rf"\b{re.escape(y)}\b", str(asked or "").lower()) or any(_key(o.get("name")) == y for o in order or []):
            return data
        if toks == n + n:
            toks = n
    at = next((i for i in range(len(toks) - len(n) + 1) if toks[i:i + len(n)] == n), None)
    if at is None:
        return data
    rest = toks[:at] + toks[at + len(n):]
    # "high school song roti canai" (Bistro T02, 21 Dec): words the AI itself set aside as noise do not count
    noise = {w for u in data.get("noise") or [] for w in hearing.as_menu_words(hearing.words(str(u)))}
    if any(w not in _FILLER and w not in _NUM and not w.isdigit() and w not in _PLAIN_REQUESTS and w not in noise
           for w in rest):
        return data
    rest = [w for w in rest if w not in noise]
    qty = _number(rest) or 1
    print(f"[Brain] '{speech}' is only the dish '{y}': written as an order")
    data["ops"] = [{"op": "add", "item": y, "qty": qty, "notes": [w for w in rest if w in _PLAIN_REQUESTS]}]
    data["intent"], data["answer_to_aisha"], data["answer"] = "order", None, None
    return data


def _span(toks, words):
    n = len(words)
    return next(((i, i + n) for i in range(len(toks) - n + 1) if toks[i:i + n] == words), None)


def no_sorry_for_what_was_written(data, speech):
    """"english maggi goreng ayam" (Bistro T85, 20 Dec): Maggi Goreng Ayam was written, and Aisha also said
    "Maaf, english maggi tak ada dalam menu". A "not on the menu" phrase that runs into a dish written this turn
    is only the start of that dish, said with a stray word. ("nasi ayam penyet" goes further than Nasi Ayam,
    so it is still told.)"""
    lost = data.get("unmatched") or []
    if not lost:
        return data
    toks = hearing.as_menu_words(hearing.words(hearing.fix(str(speech))))
    spans = []
    for o in data.get("ops") or []:
        name = _key(o.get("with") if o.get("op") == "replace" else o.get("item"))
        sp = _span(toks, name.split()) if name else None
        if o.get("op") in ("add", "replace") and sp:
            spans.append((sp, name))
    keep = []
    for u in lost:
        sp = _span(toks, hearing.as_menu_words(hearing.words(hearing.fix(str(u)))))
        inside = sp and next((nm for (a, b), nm in spans if sp[0] < b and a < sp[1] and sp[1] <= b), None)
        if inside:
            print(f"[Brain] '{u}' is part of '{inside}', which was written: not 'not on the menu'")
        else:
            keep.append(u)
    data["unmatched"] = keep
    return data


_EGGS = {"telur goreng", "telur mata"}


_EGG_ON_TOP = re.compile(r"\btelur(?:\s+(?:goreng|mata))?\s+(?:kat\s+|di\s+)?atas\b", re.I)


def one_egg_on_top(data, speech, order=None):
    """"satu, letak telur atas, telur goreng atas": one fried egg on top, said twice - not a Telur Goreng and a Telur
    Mata. Two egg items made from one "... atas" request are one Telur Mata, written "atas"."""
    toks = hearing.words(speech)
    eggs = [o for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item")) in _EGGS]
    if order and not eggs and _EGG_ON_TOP.search(" ".join(toks)) and "telur mata" in MENU \
            and not any(_key(o.get("item")) and "telur" in _key(o.get("item")) for o in data.get("ops") or []):
        print("[Brain] an egg on top was asked for: one Telur Mata")
        data.setdefault("ops", []).append({"op": "add", "item": "telur mata", "qty": 1, "notes": ["letak atas"]})
        data["intent"] = "order"
        return data
    if "atas" not in toks or len({_key(o.get("item")) for o in eggs}) < 2 or "telur mata" not in MENU:
        return data
    if sum(1 for t in toks if t in _WORD_NUM and _WORD_NUM[t] > 1) or any(t.isdigit() and int(t) > 1 for t in toks):
        return data                                   # "dua telur" - maybe really two
    keep = eggs[0]
    keep.update({"item": "telur mata", "qty": 1, "notes": ["letak atas"]})
    data["ops"] = [o for o in data["ops"] if o is keep or o not in eggs]
    print("[Brain] one egg on top, said twice: one Telur Mata")
    return data


_JUST_ASKING_MENU = {"menu", "apa", "ada", "je", "ke", "tu", "ni", "ini", "itu", "kak", "bang", "dik", "boss", "bos", "the"}


def menu_alone(data, speech):
    """"menu" / "apa" alone was answered "maaf, saya tak pasti": it is not a question Aisha can answer, she says how
    to order."""
    toks = hearing.words(speech)
    if toks and set(toks) <= _JUST_ASKING_MENU and not data.get("ops"):
        data["intent"], data["answer"] = "other", None
    return data


_ABOUT_THE_FOOD = {"makanan", "makan", "minuman", "minum", "sedap", "best", "special", "spesel", "istimewa",
                   "signature", "singgi", "popular", "famous", "terkenal", "recommend", "cadang", "cadangkan", "laku",
                   "favourite", "favorite", "bestseller", "power", "padu"}


def food_question_is_a_recommendation(data, speech):
    """"makanan apa yang singgi" (signature, Bistro T88, 21 Dec) answered "maaf, saya tak pasti": a question about
    the food that the AI could not answer is answered with the shop's bestsellers, never "I don't know"."""
    if data.get("intent") != "question" or data.get("ops") or "tak pasti" not in str(data.get("answer") or "").lower():
        return data
    toks = hearing.words(speech)
    if set(toks) & _ABOUT_THE_FOOD or ({"apa", "ada"} <= set(toks) <= {"apa", "ada", "kau", "yang", "awak", "je", "kat", "sini"}):
        print(f"[Brain] '{speech}' asks about the food: the bestsellers, not 'tak pasti'")
        data["intent"], data["answer"] = "recommend", None
    return data


def tarik_is_a_note(data):
    """"nescafe tarik" where the menu has Nescafe but no Nescafe Tarik: the drink, pulled - never "tak ada dalam menu"."""
    keep = []
    for u in data.get("unmatched") or []:
        w = hearing.as_menu_words(hearing.words(str(u)))
        if len(w) >= 2 and w[-1] == "tarik" and " ".join(w[:-1]) in MENU and " ".join(w) not in MENU:
            print(f"[Brain] '{u}': {' '.join(w[:-1])}, tarik")
            data.setdefault("ops", []).append({"op": "add", "item": " ".join(w[:-1]), "qty": 1, "notes": ["tarik"]})
            continue
        keep.append(u)
    data["unmatched"] = keep
    return data


_COLD_TEA_WORDS = {"o", "c", "ais", "tarik", "halia", "limau", "lemon", "panas"}


def teh_alone_is_asked(data, speech, asked=None):
    """"order teh 1" (Sek 6 T41, 25 Dec) was written as Teh O: black tea for someone who said plain teh. Where the shop
    has no plain Teh on the menu, Aisha asks which one."""
    if "teh" in MENU or not {"teh tarik", "teh o"} <= set(MENU):
        return data
    toks = hearing.as_menu_words(hearing.words(speech))
    after = [set(toks[i + 1:i + 2]) for i, t in enumerate(toks) if t == "teh"]
    if len(after) != 1 or set(toks) & {"o", "0"} or after[0] & _COLD_TEA_WORDS:
        return data
    wrong = [o for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item")) == "teh o"]
    if len(wrong) != 1 or "tarik" in toks and "teh tarik" in hearing.said_items(speech):
        return data
    if data.get("_ask") or "which teh" in str(asked or "").lower():
        return data                                   # asked once already: "teh biasa je" is not asked again
    qty, notes = wrong[0].get("qty") or 1, ", ".join(wrong[0].get("notes") or [])
    print("[Brain] plain 'teh' was said: asking which one, not writing Teh O")
    data["ops"] = [o for o in data["ops"] if o is not wrong[0]]
    data["intent"], data["_ask"] = "order" if data["ops"] else "question", "lauk"
    data["_ask_text"] = "Teh ada Teh Tarik, Teh O dan Teh Ais. Nak yang mana?"
    data["_ask_ctx"] = (f"Asked which teh, qty {qty}{', notes: ' + notes if notes else ''}: teh tarik, teh o, teh ais. "
                        "They now name one of these.")
    return data


def one_ais_is_one_drink(data, speech):
    """"nescafe tarik ais kosong" (Bistro T47, 25 Dec) wrote Nescafe C Ais and Ais Kosong. The one "ais" said belongs to
    the ais kosong: the drink before it is not an iced one."""
    toks = hearing.as_menu_words(hearing.words(speech))
    adds = [o for o in data.get("ops") or [] if o.get("op") == "add"]
    if toks.count("ais") != 1 or not any(_key(o.get("item")) == "ais kosong" for o in adds) \
            or "ais kosong" not in " ".join(toks):
        return data
    for o in adds:
        name = _key(o.get("item")) or ""
        if name == "ais kosong" or "ais" not in name.split():
            continue
        base = [w for w in name.split() if w != "ais" and w in toks]
        start = _span(toks, base) if base else None
        if not start:
            continue
        pulled = toks[start[1]:start[1] + 1] == ["tarik"]
        for item, notes in ((" ".join(base + ["tarik"]), []) if pulled else (" ".join(base), []),
                            (" ".join(base), ["tarik"] if pulled else [])):
            if item in MENU:
                print(f"[Brain] one 'ais' was said, for the ais kosong: '{name}' is '{item}'")
                o["item"] = item
                o["notes"] = list(o.get("notes") or []) + [x for x in notes if x not in (o.get("notes") or [])]
                break
    return data


def _drink_said(toks):
    """(menu drink, notes) for words that are only a drink and how it is wanted, else None."""
    for n in range(len(toks), 0, -1):
        name, rest = " ".join(toks[:n]), toks[n:]
        if name in MENU:
            ok = all(w in {"panas", "suam", "tarik", "kosong"} or w in _NUM or w.isdigit() for w in rest)
            return (name, [w for w in rest if w in {"panas", "suam", "tarik", "kosong"}]) if ok else None
    return None


def not_this_but_that(data, speech, order):
    """"bukan nescafe ais, nescafe tarik panas" (Bistro T47, 25 Dec) left "Nescafe C Ais (tarik panas)" on the order. The
    line that was wrong goes and the drink they named takes its place. So does "panas" said alone right after one
    iced drink was the only one written."""
    toks = [t for t in hearing.as_menu_words(hearing.words(speech)) if t not in ("nak", "saya", "eh", "tapi")]
    lines = [(_key(o.get("name")), o) for o in order or []]
    if toks == ["panas"]:
        iced = [(k, o) for k, o in lines if k and "ais" in k.split() and k != "ais kosong"]
        if len(iced) != 1:
            return data
        old, base = iced[0], [w for w in iced[0][0].split() if w != "ais"]
        new = next((y for y in (" ".join(base + ["panas"]), " ".join(base)) if y in MENU), None)
        got = (new, [] if new and new.endswith("panas") else ["panas"]) if new else None
    elif toks[:1] == ["bukan"] and len(toks) >= 3:
        got = old = None
        for i in range(2, len(toks)):                 # the right drink is on the order already: only how it is wanted
            right = _drink_said(toks[i:])
            if right and right[1] and any(k == right[0] for k, _ in lines) and not any(
                    k and set(toks[1:i]) <= set(k.split()) for k, _ in lines):
                data.update(ops=[{"op": "note", "item": right[0], "notes": right[1]}], unmatched=[], noise=[],
                            intent="order", answer=None, answer_to_aisha=None)
                return data
        for i in range(len(toks) - 1, 1, -1):
            wrong = set(toks[1:i])
            hit = [(k, o) for k, o in lines if k and wrong <= set(k.split())]
            got = _drink_said(toks[i:]) if len(hit) == 1 else None
            if got and got[0] != hit[0][0]:
                old = hit[0]
                if len(got[0].split()) >= 2 or toks[i:][0] in ("nescafe", "kopi", "teh", "milo", "horlicks", "neslo"):
                    if i == 2 or toks[i] == toks[1]:
                        break
            got = None
    else:
        return data
    if not got or not old:
        return data
    print(f"[Brain] '{speech}': {old[0]} was wrong, it is {got[0]} {got[1]}")
    data.update(ops=[{"op": "remove", "item": old[0]},
                     {"op": "add", "item": got[0], "qty": old[1].get("qty") or 1, "notes": got[1]}],
                unmatched=[], noise=[], intent="order", answer=None, answer_to_aisha=None)
    return data


def maggi_is_not_mee(data, speech):
    """"maggi baby" (Bistro T83, 25 Dec) was written as Mee Goreng, with "maggi baby tak ada dalam menu". A noodle that was
    said is never swapped for another."""
    toks = set(hearing.as_menu_words(hearing.words(speech)))
    if "maggi" not in toks or toks & {"mee", "mi", "mie"}:
        return data
    for o in data.get("ops") or []:
        name = str(o.get("item") or "").lower()
        if o.get("op") == "add" and name.startswith("mee ") and "maggi " + name[4:] in MENU:
            print(f"[Brain] maggi was said, not '{name}'")
            o["item"] = "maggi " + name[4:]
    if any(str(o.get("item") or "").lower().startswith("maggi ") for o in data.get("ops") or []):
        data["unmatched"] = [u for u in data.get("unmatched") or []
                             if hearing.as_menu_words(hearing.words(str(u))) not in (["maggi", "baby"], ["maggi", "goreng", "baby"])]
    return data


_READ_IT_TO_ME = re.compile(r"\bbaca(?:kan)?\b.*\bmenu\b|\bmenu\b.*\bbacakan\b|\btak\s+(?:pandai|boleh|reti)\s+(?:mem)?baca\b"
                            r"|\bsuruh\b.*\bmenu\b|\bmenu\b.*\bsuruh\b", re.I)


def read_me_the_menu(data, speech):
    """"saya tak pandai baca, awak bacakan menu boleh" (Signature T30, 25 Dec) got silence, and "diorang suruh minta dekat
    Aisyah" was sent back to the staff. Aisha says what is good here."""
    if data.get("ops") or not _READ_IT_TO_ME.search(" ".join(hearing.words(speech))):
        return data
    data.update(intent="recommend", answer=None, unmatched=[], noise=[])
    return data


_PRICE_THEN_QUOTE = re.compile(r"^(.+?)\s+(?:rm\s*)?(\d{1,2})(?:\s+(?:ringgit|rm))?\s+dia\s+(?:kata|cakap)\s+(?=.*\S)", re.I)


def what_aisha_said_is_not_an_order(speech):
    """"murtabak kambing 12, dia kata. Saya nak bihun goreng" (Bistro T14, 25 Dec): they were telling each other the price
    Aisha had just given, and a Murtabak Kambing was written. A dish with its own price and "dia kata" is left out."""
    m = _PRICE_THEN_QUOTE.match(str(speech or ""))
    if m:
        name = " ".join(hearing.as_menu_words(hearing.words(m.group(1))))
        if name in MENU and int(MENU[name].get("price") or 0) == int(m.group(2)):
            print(f"[Brain] '{m.group(0).strip()}' repeats a price Aisha gave: not an order")
            return speech[m.end():]
    return speech


def _more_said(speech):
    return any(w in _MORE_WORDS or w.isdigit() for w in hearing.words(speech))


def the_order_read_out_again(data, speech, order):
    """Bistro T70, 25 Dec: with teh ais, milo ais and teh tarik ordered, the customer listed their drinks once more to
    add the one that was missed ("air teh tarik teh ais milo ais teh khulafa") and got two of each. Three or more
    dishes already on the order, named again with no number and no "lagi", are the same ones."""
    on = {str(l.get("name", "")).lower() for l in order or []}
    ops = data.get("ops") or []
    again = [o for o in ops if o.get("op") == "add" and _key(o.get("item")) in on and not o.get("notes")
             and int(o.get("qty") or 1) == 1]
    if len(again) < 3 or _more_said(speech):
        return data
    print(f"[Brain] '{speech}' reads the order out again: {[o['item'] for o in again]} not doubled")
    data["ops"] = [o for o in ops if not any(o is x for x in again)]
    return data


def one_dish_named_at_betul(data, speech, order, asked=None):
    """Bistro T26, 25 Dec: after "Bru Coffee (kurang manis). Betul ke pesanan ni?" the customer said "bru coffee satu"
    to say yes, that one - and a second coffee went to the kitchen."""
    ops = data.get("ops") or []
    if "betul ke" not in str(asked or "").lower() or len(ops) != 1 or len(order or []) != 1:
        return data
    o, line = ops[0], order[0]
    if o.get("op") == "add" and not o.get("notes") and _key(o.get("item")) == str(line.get("name", "")).lower() \
            and int(o.get("qty") or 1) == int(line.get("qty") or 1) \
            and not set(hearing.words(speech)) & {"lagi", "tambah", "another", "more", "extra"}:
        print(f"[Brain] '{speech}' names the only dish read back: not ordered twice")
        data["ops"] = []
    return data


def a_general_word_in_front(data, speech):
    """"air laici ais" (Bistro T84, 25 Dec) got "air lychee ais tak ada dalam menu" while Lychee Ais is sold. "air",
    "roti" or "minuman" in front of a full menu name is no other dish."""
    left, ops = [], list(data.get("ops") or [])
    for u in data.get("unmatched") or []:
        w = hearing.as_menu_words(hearing.words(hearing.fix(str(u))))
        if len(w) > 2 and w[0] in ("air", "roti", "minuman") and " ".join(w) not in MENU:
            w = w[1:]
        name = " ".join(w)
        if len(w) < 2 or name not in MENU or "staff" in name:
            left.append(u)
            continue
        if not any(_key(o.get(f)) == name for o in ops for f in ("item", "with") if o.get(f)):
            toks, n = hearing.as_menu_words(hearing.words(speech)), len(w)
            at = next((i + n for i in range(len(toks)) if toks[i:i + n] == w), None)
            if at is None:                            # not said like that: the AI's own words, so nothing is written
                left.append(u)
                continue
            qty = _number(toks[at:at + 1])
            print(f"[Brain] '{u}' is '{name}' on the menu: written")
            ops.append({"op": "add", "item": name, "qty": qty or 1, "notes": []})
    data["ops"], data["unmatched"] = ops, left
    return data


def nipis_kept(data, speech, order):
    """"Nescafe O nipis kurang manis" (Bistro T09, 25 Dec): "nipis" (thin) was lost, and saying it again got "dah ada
    dalam pesanan". After "limau" it is the lime, not a request. "gula nipis" alone is no dish we lack."""
    said = hearing.words(speech)
    data["unmatched"] = [u for u in data.get("unmatched") or [] if hearing.words(str(u)) not in (["gula", "nipis"], ["nipis"])]
    if not any(w == "nipis" and (i == 0 or said[i - 1] != "limau") for i, w in enumerate(said)):
        return data
    ops = data.get("ops") or []
    if any("nipis" in str(n).lower() for o in ops for n in o.get("notes") or []):
        return data
    drink = lambda k: str((MENU.get(k) or {}).get("category")) == "drink"
    toks = hearing.as_menu_words(said)
    named = lambda k: any(toks[i:i + len(k.split()) + 1] == k.split() + ["nipis"] for i in range(len(toks)))
    mine = [o for o in ops if o.get("op") in ("add", "note") and drink(_key(o.get("item")))]
    mine = [o for o in mine if named(_key(o["item"]))] or mine
    if len(mine) == 1:
        mine[0]["notes"] = ["nipis"] + list(mine[0].get("notes") or [])
    elif not ops:
        lines = [k for k in (str(l.get("name", "")).lower() for l in order or []) if named(k)]
        if len(lines) == 1:
            data["ops"], data["intent"] = [{"op": "note", "item": lines[0], "qty": None, "notes": ["nipis"]}], "order"
    return data


def asked_with_a_request(data):
    """"Maggi goreng pedas dengan maggi goreng biasa sama harga ke" (Signature T30, 25 Dec) was answered "maggi goreng
    pedas tidak ada dalam menu". A request on a dish we sell can be asked for, at the same price."""
    def put_right(m):
        dish, how = _key(m.group(1).strip()), m.group(2)
        if not dish or " ".join(hearing.as_menu_words(hearing.words(m.group(1)))) not in MENU:
            return m.group(0)
        return f"{dish.capitalize()} boleh minta {how.lower()}, harga sama."
    if data.get("answer"):
        data["answer"] = re.sub(r"([A-Za-z ]+?)\s+((?:tak |kurang |lebih )?(?:pedas|manis))\s+(?:tidak|tak|tiada)\s+ada\s+(?:dalam|di)\s+menu(?:\s+kami)?\.?",
                                put_right, str(data["answer"]), flags=re.I)
    return data


def size_kept(data, speech, order):
    """"Ais kosong besar" (Sek 6 T47, 26 Dec) was said twice and sent without "besar"; "teh o ais cawan besar"
    (Signature T31) was answered "okey, takpe". A big or small glass is written on the drink it was said after."""
    toks = [t for t in hearing.as_menu_words(hearing.words(speech)) if t not in ("cawan", "gelas", "yang", "size", "saiz")]
    ops = list(data.get("ops") or [])
    on = [str(l.get("name", "")).lower() for l in order or []]
    changed = False
    for i, size in enumerate(toks):
        if size not in ("besar", "kecil") or (i and toks[i - 1] in ("tak", "nak", "lebih", "kurang")):
            continue
        run = next((" ".join(toks[i - n:i]) for n in range(min(i, 5), 0, -1) if " ".join(toks[i - n:i]) in MENU), None)
        if not run or f"{run} {size}" in MENU or str(MENU[run].get("category")) != "drink":
            continue
        mine = [o for o in ops if o.get("op") in ("add", "note", "set_qty") and _key(o.get("item")) == run]
        if mine:
            if not any(size in hearing.words(str(n)) for o in mine for n in o.get("notes") or []):
                mine[-1]["notes"] = list(mine[-1].get("notes") or []) + [size]
        elif run in on and not ops:
            if not any(size in (l.get("modifiers") or []) for l in order if str(l.get("name", "")).lower() == run):
                ops.append({"op": "note", "item": run, "qty": None, "notes": [size]})
                changed = True
    for o in ops:                                     # "besar, ais besar" on Teh O Ais is one request
        notes = [str(n).lower() for n in o.get("notes") or []]
        for size in ("besar", "kecil"):
            if size in notes and f"ais {size}" in notes and "ais" in str(o.get("item") or "").lower().split():
                o["notes"] = [n for n in o["notes"] if str(n).lower() != f"ais {size}"]
    data["ops"] = ops
    if changed:
        data["intent"] = "order"
    return data


def one_set_is_no_note(data):
    """"telur tiga suku masak satu set" (Bistro T42, 26 Dec): "satu set" is how many, not a note for the kitchen."""
    a_set = lambda n: " ".join(hearing.words(str(n or ""))) in ("satu set", "1 set", "set")
    if a_set(data.get("order_note")):
        data["order_note"] = None
    for o in data.get("ops") or []:
        if any(a_set(n) for n in o.get("notes") or []):
            o["notes"] = [n for n in o["notes"] if not a_set(n)]
    return data


def note_copied_from_another_line(data, speech, alternatives, order):
    """Bistro T39, 27 Dec: teh tarik and nescafe ais were kurang manis, then "teh ais" alone was written (and sent)
    kurang manis too. A request that is on another line, with none of its words said now, is that line's own."""
    heard = _heard_words(speech, alternatives) | set(hearing.words(speech))
    theirs = {str(m).lower() for l in order or [] for m in l.get("modifiers") or []}
    if heard & {"sama", "semua", "macam", "same", "both"}:
        return data                                   # "teh ais, sama juga"
    for o in data.get("ops") or []:
        if o.get("op") != "add":
            continue
        own = {str(m).lower() for l in order or [] if str(l.get("name", "")).lower() == _key(o.get("item"))
               for m in l.get("modifiers") or []}     # "satu lagi" of a bungkus drink is bungkus too
        rest = heard - set(str(o.get("item") or "").lower().split())      # "manis" sounds like the "ais" of teh ais
        copied = [n for n in o.get("notes") or [] if str(n).lower() in theirs - own and hearing.words(str(n))
                  and not any(w in heard or _sounds_like_one_of(w, rest) for w in hearing.words(str(n)))]
        if copied:
            print(f"[Brain] {copied} was said for another line, not for '{o.get('item')}'")
            o["notes"] = [n for n in o["notes"] if n not in copied]
    return data


_COOKED = r"(?:(separuh|setengah|half|1/2)|(tiga\s+suku|3/4))\s+(?:masak|boil(?:ed)?)"


def egg_said_with_how_it_is_cooked(data, speech):
    """"roti bakar telur separuh masak" (Bistro T31, 27 Dec) was written Roti Bakar Telur (separuh masak): the egg is
    the half-boiled one, on its own plate. The same for "tosai satu dengan telur tiga suku masak"."""
    said = " ".join(hearing.words(speech))
    m = re.search(r"\btelur\s+" + _COOKED, said)
    egg = ("telur 1/2 masak" if m.group(1) else "telur 3/4 masak") if m else None
    if egg not in MENU:
        return data
    ops = data.get("ops") or []
    for o in list(ops):
        k = _key(o.get("item")) or ""
        base = k[:-len(" telur")] if k.endswith(" telur") else None
        if o.get("op") != "add" or not base:
            continue
        plain = next((b for b in (base, base + " biasa") if b in MENU), None)
        toks = " ".join(hearing.as_menu_words(hearing.words(speech)))
        own = [x.end() for x in re.finditer(re.escape(k) + r"\b", toks)]
        cooked = [x.end() for x in re.finditer(re.escape(k) + r"\s+" + _COOKED, toks)]
        if not plain or len(own) > len(cooked):       # "roti telur satu, telur separuh masak": both were said
            continue
        print(f"[Brain] '{speech}': '{egg}' is its own plate, not '{k}'")
        o["item"] = plain
        o["notes"] = [n for n in o.get("notes") or []
                      if not set(hearing.words(str(n))) <= {"telur", "separuh", "setengah", "half", "tiga", "suku", "1/2", "3/4", "1", "2", "3", "4", "masak"}]
        if not any(_key(x.get("item")) in _EGG_PAIRS + _ONE_EGG for x in ops):
            ops.append({"op": "add", "item": egg, "qty": 1, "notes": []})
    data["ops"] = ops
    return data


def spread_after_the_bread(data, speech):
    """"roti bakar kaya planta" (Bistro T31, 27 Dec) was written as two dishes, Roti Bakar Kaya and Roti Planta. The
    word after a bread that was named is spread on it."""
    ops = data.get("ops") or []
    toks = hearing.as_menu_words(hearing.words(speech))
    has = lambda name: any(toks[i:i + len(name)] == name for i in range(len(toks)))
    for o in list(ops):
        k = (_key(o.get("item")) or "").split()
        if o.get("op") != "add" or len(k) != 2 or k[0] != "roti" or k[1] not in _SPREADS or has(k):
            continue
        bread = next((x for x in ops if x is not o and x.get("op") == "add" and (_key(x.get("item")) or "").startswith("roti ")
                      and has(_key(x["item"]).split() + [k[1]])), None)
        if bread:
            print(f"[Brain] '{k[1]}' is spread on '{bread['item']}', not a dish of its own")
            bread["notes"] = list(bread.get("notes") or []) + [k[1]]
            ops = [x for x in ops if x is not o]
    data["ops"] = ops
    return data


def no_gravy_in_a_drink(data):
    """"banjir" (Bistro T27, 27 Dec), said alone, was written on Teh O Limau Ais. Gravy never goes on a drink."""
    keep = []
    for o in data.get("ops") or []:
        if o.get("op") in ("add", "note") and str((MENU.get(_key(o.get("item"))) or {}).get("category")) == "drink":
            notes = [n for n in o.get("notes") or [] if not set(hearing.words(str(n))) & {"banjir", "kuah"}]
            if len(notes) != len(o.get("notes") or []):
                print(f"[Brain] {o.get('notes')} is not for a drink ('{o.get('item')}')")
                o["notes"] = notes
                if o["op"] == "note" and not notes:
                    continue
        keep.append(o)
    if not keep and data.get("ops"):
        data["intent"] = "unclear"
    data["ops"] = keep
    return data


def no_egg_is_no_cancel(data, speech, asked=None):
    """Signature T41, 27 Dec: after "nak try roti canai telur?" the customer said "roti canai biasa, telur tak nak" and
    both roti canai were taken off. They turned down the egg, not the roti."""
    ops = data.get("ops") or []
    said = " ".join(hearing.words(speech))
    if "telur" not in str(asked or "").lower() or not re.search(r"\btelur\s+(?:tak|x|tidak)\s*(?:nak|mahu|mau)\b|\b(?:tak|x|tidak)\s*(?:nak|mahu|mau)\s+telur\b", said):
        return data
    keep = [o for o in ops if o.get("op") not in ("remove", "clear") or "telur" in str(o.get("item") or "").split()]
    if ops and not keep:
        print(f"[Brain] '{speech}' turns down the egg: nothing is taken off")
        data.update(ops=[], answer_to_aisha="no", unmatched=[], noise=[])
    return data


_AMOUNTS = {"sikit", "sedikit", "banyak", "kurang", "lebih"}
_SAYS_AMOUNT = _AMOUNTS | {"less", "little", "more", "extra", "tambah", "lagi", "tak", "tidak", "x", "no", "jangan", "tanpa", "separuh", "half", "light"}


def amount_nobody_said(data, speech, alternatives=None):
    """"batu jah tengok ais 2" (Signature T41, 28 Dec) wrote "tak nak ais banyak" and "ais sikit" on three drinks
    already ordered, and it was sent. "Sikit" or "banyak" is only written on a line when something like it was said.
    "tak payah lagu" (Bistro T88) is about the music, not the food."""
    heard = _heard_words(speech, alternatives) | set(hearing.words(speech))
    said = any(w in _SAYS_AMOUNT or w[:6] == "sikit" for w in heard)
    keep = []
    for o in data.get("ops") or []:
        notes = o.get("notes") or []
        left = [n for n in notes if "lagu" not in hearing.words(str(n))
                and not (o.get("op") == "note" and not said and set(hearing.words(str(n))) & _AMOUNTS)]
        if len(left) != len(notes):
            print(f"[Brain] '{speech}': {[n for n in notes if n not in left]} was not asked for '{o.get('item')}'")
            o["notes"] = left
            if o.get("op") == "note" and not left:
                continue
        keep.append(o)
    if data.get("ops") and not keep:
        data["intent"] = "unclear"
    data["ops"] = keep
    return data


def kai_is_not_kailan(data, speech, alternatives=None):
    """"kai satu" (Signature T40, 28 Dec) was written as Kailan Goreng; the customer wanted teh ais. Half a word is
    not a dish: she asks again."""
    heard = hearing.words(speech)
    if "kai" not in heard or re.search(r"\bkai\s*lan\b", " ".join(heard)) or any(w.startswith(("kail", "kaya")) for w in _heard_words(speech, alternatives)):
        return data
    keep = [o for o in data.get("ops") or [] if not (o.get("op") == "add" and str(o.get("item") or "").lower().startswith("kailan"))]
    if len(keep) != len(data.get("ops") or []):
        print(f"[Brain] '{speech}': 'kai' is not kailan")
        data["ops"] = keep
        if not keep:
            data["intent"] = "unclear"
    return data


def drink_we_do_not_have(data, speech):
    """"air tebu" (Sek 6 T27, 28 Dec) was taken for noise. It is a real drink; she says it is not on the menu."""
    if " ".join(hearing.words(speech)) == "french toast" and "french toast" not in MENU and not data.get("ops"):
        data.update(unmatched=["french toast"], intent="order", noise=[])      # Signature T29, 29 Dec
        return data
    for drink in ("air tebu", "air kelapa"):
        word = drink.split()[1]
        if data.get("ops") or data.get("unmatched") or word not in hearing.words(speech) or any(word in k.split() for k in MENU):
            continue
        if re.fullmatch(r"(?:(?:saya|nak|mahu|order|bagi|satu|dua|tiga|ada|ais|\d+)\s+)*air\s+" + word + r"(?:\s+(?:ais|satu|dua|tiga|ada|tak|\d+))*",
                        " ".join(hearing.words(speech))):
            data.update(unmatched=[drink], intent="order", noise=[])
    return data


def the_naan_with_its_cheese(data, speech):
    """"nancy mozzarella satu" (Bistro T85, 29 Dec) was written Naan Cheese, and "nan garlic cheese" (Signature T29)
    Naan Garlic with the note "cheese": another naan, at another price. The menu has both."""
    said = " ".join(hearing.words(speech))
    moz = next((k for k in MENU if re.fullmatch(r"naan mozz[ae]rella cheese|naan cheese mozz[ae]rella", k)), None)
    says_moz = re.search(r"\b(?:naan|cheese)\s+mozz?[ae]rell?a\b|\bmozz?[ae]rell?a\s+(?:cheese|naan)\b", said)
    ops = data.get("ops") or []
    for o in ops:
        if o.get("op") not in ("add", "replace"):
            continue
        field = "with" if o.get("op") == "replace" else "item"
        k = _key(o.get(field))
        notes = [str(n).lower() for n in o.get("notes") or []]
        if k == "naan cheese" and moz and says_moz and "garlic" not in said and len(re.findall(r"\bnaan\b", said)) < 2 \
                and not any("mozz" in str(x.get("item")) for x in ops):
            print(f"[Brain] '{speech}': '{moz}', not 'naan cheese'")
            o[field] = moz
            o["notes"] = [n for n in o.get("notes") or [] if not re.fullmatch(r"mozz?[ae]rell?a(?: cheese)?", str(n).lower())]
        elif k == "naan garlic" and "cheese" in notes and "naan cheese garlic" in MENU:
            print(f"[Brain] '{speech}': naan garlic with cheese is on the menu as 'naan cheese garlic'")
            o[field] = "naan cheese garlic"
            o["notes"] = [n for n in o["notes"] if str(n).lower() != "cheese"]
    return data


def written_is_not_missing(data):
    """"Maggi goreng besar" (Bistro T20, 29 Dec) was written down and in the same breath said to be not on the menu.
    A request beside a longer one that says it ("kurang", "ais kurang": Bistro T87) is written once."""
    ops = [o for o in data.get("ops") or [] if o.get("op") in ("add", "note", "replace")]
    for o in ops:
        notes = o.get("notes") or []
        if any(str(n).lower().strip() == "kurang" for n in notes) and any(re.match(r"kurang \w|\w+ kurang$", str(n).lower()) for n in notes):
            o["notes"] = [n for n in notes if str(n).lower().strip() != "kurang"]
    written = [set(hearing.words(str(o.get("item") or ""))) | {w for n in o.get("notes") or [] for w in hearing.words(str(n))}
               for o in ops if o.get("op") == "add"]
    data["unmatched"] = [u for u in data.get("unmatched") or []
                         if not any(set(hearing.as_menu_words(hearing.words(str(u)))) <= w for w in written)]
    return data


_TAKES_IT_BACK = re.compile(r"\b(?:batal|batalkan|cancel|cancelkan)(?:\s+(?:sorry|lah|la|ya|ye|je|tu|itu|yang|order))*$", re.I)


def taken_back_at_once(data, speech):
    """"roti sardin bungkus satu oh sorry sorry batalkan sorry" (Signature T47, 29 Dec) was written down. One dish
    named and taken back in the same sentence is not ordered."""
    ops = data.get("ops") or []
    if len(ops) != 1 or ops[0].get("op") != "add" or not _TAKES_IT_BACK.search(" ".join(hearing.words(speech))):
        return data
    print(f"[Brain] '{speech}': taken back in the same sentence, not written")
    data.update(ops=[], unmatched=[], noise=[], intent="other")
    return data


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
    data = one_more_of_the_last(data, speech, order)               # "satu lagi" is one more of the last thing
    data = no_copy_of_the_order(data, speech, alternatives, order) # "lagi" alone does not order it all again
    data = not_the_line_again(data, speech, alternatives, order)   # the line already there is not a second one
    data = kandar_said(data, speech)                               # "nasi kandar ..." is read by the shop's rule
    data = rice_with_fried(data, speech, order)                    # "nasi ayam goreng" is nasi ayam, not fried rice
    data = no_stand_ins(data, speech, alternatives)                 # never a substitute for a dish we lack
    data = no_unsaid_words(data, speech, alternatives)             # never a word the customer did not say
    data = no_guess_for_an_unknown_word(data, speech, alternatives)  # never a guess for a word that means nothing
    data = nothing_of_it_was_said(data, speech, alternatives, order)  # "tok garing" is never Teh C Ais
    data = never_a_staff_item(data)                                # staff-price items are not for tables
    data = what_the_ai_could_not_place(data, speech, order)        # a dish said word for word is written
    data = changes_need_a_word(data, speech, alternatives, asked)  # nothing removed or swapped unasked
    data = not_a_new_dish(data, speech, order)                     # repeating a dish is not ordering another
    data = exact_names_win(data, speech, alternatives)             # names said word for word win
    data = repair(data, speech)                                    # a note that names an item is an item
    data = nasi_kandar(data, speech)                               # "nasi kandar ayam" is rung as nasi ayam
    data = no_swapped_word(data, speech)                           # "ikan bakar" is not ikan goreng + "bakar"
    data = ais_or_panas_left_out(data)                             # "sirap bandung" where only the ais one is sold
    data = dish_with_a_request(data, speech)                       # "maggi goreng pedas" is Maggi Goreng (pedas)
    data = cancel_the_whole_order(data, speech, order)             # "tak jadi order lah bye" is never sent
    data = tarik_is_a_note(data)                                   # "nescafe tarik" is Nescafe, tarik
    data = nasi_kandar_guess(data, speech, alternatives)           # no Nasi Ayam for a nasi kandar with no ayam said
    data = a_dish_asked_for_is_an_order(data, speech)              # "... nak roti canai" is never chit-chat
    data = a_dish_alone_is_an_order(data, speech, order, asked)             # "maggi goreng" alone is never a "no"
    data = one_egg_on_top(data, speech, order)                     # "telur atas, telur goreng atas" is one egg
    data = menu_alone(data, speech)                                # "menu" alone: how to order, not "tak pasti"
    data = food_question_is_a_recommendation(data, speech)         # "makanan apa yang best": the bestsellers
    data = notes_guard.cancel_kept(data, speech, order)            # "tak jadi teh ais" removes it
    data = notes_guard.keep_requests(data, speech, order)          # a request that was said is written down
    data = notes_guard.sides_are_notes(data, speech, order)        # "kuah kari campur dal" is a note
    data = notes_guard.temperature_kept(data, speech)              # "ais" / "panas" after a drink is kept
    data = a_named_item_is_not_a_note(data, speech, order)         # "teh ais ais kosong" is two drinks
    data = same_item_again(data, speech, order)                    # a remark about an item already ordered
    data = a_lone_menu_word(data, speech)                          # "ayam" alone is never "not on the menu"
    data = here_or_away_is_a_new_line(data, speech, order)         # "teh tarik minum sini" after a bungkus one
    data = one_of_each_way(data, speech)                           # "satu bungkus satu minum sini": two lines
    data = no_note_from_another_dish(data, speech)
    data = flavour_not_dropped(data, speech)
    data = part_of_a_line(data, speech, order)                     # "tukar satu jadi bungkus": one of the two
    data = here_notes_plain(data)                                  # "untuk makan di kedai" -> "minum sini"
    data = asing_kept(data, speech)                                # "kuah kari asing" keeps "asing"
    data = request_said_alone(data, speech)                        # "roti bakar ... mahu plantas"
    heard_nothing = [str(u) for u in data.get("unmatched") or []]
    data["unmatched"] = notes_guard.real_unmatched(data.get("unmatched"), speech)
    # what was said but could not be read: kept for the record, and Aisha says that she missed something
    data["noise"] = [u for u in heard_nothing if u not in data["unmatched"]] + data.pop("_unheard", [])
    data = side_asked_for_is_an_item(data, speech)                 # "tambah telur dadar satu" is on the bill
    data = drink_name_as_a_note(data)                              # "Extra Joss Mangga (extra jones)"
    data = notes_split_apart(data, speech)                         # "kurang", "manis" -> "kurang manis"
    data = requests_left_out(data, speech)                         # "roti sardin bawang cili telur"
    data = asking_is_not_a_dish(data)                              # "mummy nak air apa"
    data = teh_panas(data)                                         # never "tak ada dalam menu"
    data = this_not_that(data, speech, order)                      # "nescafe bukan coffee"
    data = note_meant_for_the_other_drink(data, speech)
    data = note_that_names_its_dish(data)                          # "Nasi Ayam (ada ayam)"
    data = indomie_not_dropped(data, speech)
    data = table_number_is_not_missed(data)                        # "... meja 62"
    data = menu_and_paying(data, speech)                           # "nak tengok menu", "nak bayar"
    data = something_else_than_the_bestsellers(data, speech, asked)  # "tak nak yang best seller"
    data = one_dish_said_twice(data, speech)                       # "nescafe tarik nescafe tarik kurang manis"
    data = kosong_cut_off_at_the_start(data, speech, order)        # "[ais] kosong dua maggi goreng"
    data = meat_on_its_own(data, speech, asked)                    # "kambing satu plate", "daging ala carte"
    data = food_request_on_a_drink(data)                           # "sambal belacan" on a juice
    data = talk_that_is_no_dish(data, speech)                              # "mummy nak air apa"
    data = eggs_counted_one_by_one(data, speech)                   # "telur separuh masak dua biji" is one plate of two
    data = order_note_repeats_a_dish(data)                         # "hantarkan air suam"
    data = where_is_my_order(data, speech, order)                  # "tadi aku order air kosong dua, mana?"
    data = no_sorry_for_what_was_written(data, speech)             # "english maggi" is part of Maggi Goreng Ayam
    data = own_name_is_no_request(data, speech)                    # "Daging Masak Pedas (pedas)"
    data = one_ais_is_one_drink(data, speech)                      # "nescafe tarik ais kosong"
    data = not_this_but_that(data, speech, order)                  # "bukan nescafe ais nescafe tarik panas"
    data = maggi_is_not_mee(data, speech)                          # "maggi baby"
    data = teh_alone_is_asked(data, speech, asked)                   # "teh satu" is not Teh O
    data = read_me_the_menu(data, speech)                          # "bacakan menu boleh"
    data = the_order_read_out_again(data, speech, order)           # "air teh tarik teh ais milo ais teh khulafa"
    data = one_dish_named_at_betul(data, speech, order, asked)     # "bru coffee satu" after "betul ke pesanan ni?"
    data = a_general_word_in_front(data, speech)                   # "air lychee ais", "roti naan cheese"
    data = nipis_kept(data, speech, order)                         # "nescafe o nipis"
    data = asked_with_a_request(data)                              # "maggi goreng pedas tidak ada dalam menu"
    data = size_kept(data, speech, order)                          # "ais kosong besar", "teh o ais cawan besar"
    data = one_set_is_no_note(data)                                # "telur tiga suku masak satu set"
    data = note_copied_from_another_line(data, speech, alternatives, order)   # "teh ais" is not kurang manis
    data = egg_said_with_how_it_is_cooked(data, speech)            # "roti bakar telur separuh masak"
    data = spread_after_the_bread(data, speech)                    # "roti bakar kaya planta"
    data = no_gravy_in_a_drink(data)                               # "banjir" on Teh O Limau Ais
    data = no_egg_is_no_cancel(data, speech, asked)                # "roti canai biasa, telur tak nak"
    data = amount_nobody_said(data, speech, alternatives)          # "batu jah tengok ais 2" is not "ais sikit"
    data = kai_is_not_kailan(data, speech, alternatives)           # "kai satu"
    data = drink_we_do_not_have(data, speech)                      # "air tebu"
    data = the_naan_with_its_cheese(data, speech)                  # "nancy mozzarella", "nan garlic cheese"
    data = written_is_not_missing(data)                            # "maggi goreng besar"
    data = taken_back_at_once(data, speech)                        # "roti sardin satu, oh sorry batalkan"
    data = half_boiled_named_alone(data, speech, order)            # "setengah masak"
    data = hot_plain_water(data, speech)                           # "air kosong panas"
    data = notes_said_once(data, speech)                           # "kari, kari kambing", "tambah tambah"
    data = tied_at_the_side(data, speech)                          # "teh ais bungkus ikat tepi"
    data = count_without_a_dish(data, speech, order)               # "3 biji"
    data = which_soup(data, speech, asked)                         # "nak order sup"
    return no_jumbo_here(data, speech)


def half_boiled_named_alone(data, speech, order):
    """"setengah masak" (Sek 6 T21, 30 Dec) got no eggs: with no egg on the order yet it is the half-boiled eggs."""
    said = " ".join(hearing.words(speech))
    ops = data.get("ops") or []                      # the AI may hang it on another dish: "Roti Bakar (setengah masak)"
    stray = len(ops) == 1 and ops[0].get("op") == "note" and "telur" not in str(ops[0].get("item")).lower()
    if (ops and not stray) or "telur 1/2 masak" not in MENU or any("telur" in str(i.get("name")).lower() for i in order or []) \
            or not re.fullmatch(r"(?:separuh|setengah|1/2) masak(?: (?:satu|1)(?: set)?)?", said):
        return data
    print(f"[Brain] '{speech}' is the half-boiled eggs")
    data.update(ops=[{"op": "add", "item": "telur 1/2 masak", "qty": 1, "notes": []}], unmatched=[], noise=[],
                intent="order", answer=None, answer_to_aisha=None)
    return data


def hot_plain_water(data, speech):
    """"air kosong panas" (Bistro T83, 30 Dec) lost the "panas", twice, and was taken off again. The till calls Air
    Kosong "Ais Kosong", so hot water is written as Air Suam (panas): same price, never iced."""
    if "air suam" not in MENU or not re.search(r"\bair kosong panas\b", " ".join(hearing.words(speech))):
        return data
    waters = [o for o in data.get("ops") or [] if o.get("op") == "add" and _key(o.get("item")) in ("air kosong", "ais kosong")]
    if len(waters) == 1:
        waters[0]["item"] = "air suam"
        waters[0]["notes"] = [n for n in waters[0].get("notes") or [] if str(n).lower() not in ("panas", "kosong")] + ["panas"]
    return data


def notes_said_once(data, speech):
    """"capati kari kambing" (Signature T41, 30 Dec) was sent as "kari, kari kambing": a request that is only a part of
    a longer one, said once, is written once. "tambah tambah" (Bistro T83) is no request at all."""
    said = hearing.words(speech)
    for o in data.get("ops") or []:
        notes = o.get("notes")
        if not isinstance(notes, list) or not notes:
            continue
        w = [hearing.words(str(n)) for n in notes]
        part = lambda i: any(i != j and len(w[i]) < len(w[j]) and set(w[i]) <= set(w[j]) for j in range(len(w))) \
            and all(said.count(x) == 1 for x in w[i])
        o["notes"] = [n for i, n in enumerate(notes) if not (w[i] and set(w[i]) == {"tambah"}) and not part(i)]
    return data


def tied_at_the_side(data, speech):
    """"teh ais bungkus ikat tepi mangkuk" (Signature T42, 30 Dec) lost how to tie the bag; said three times."""
    m = re.search(r"\bikat (?:tepi|mati)(?: mangkuk)?\b", " ".join(hearing.words(speech)))
    ops = [o for o in data.get("ops") or [] if o.get("op") in ("add", "note")]
    if m and len(ops) == 1 and not any("ikat" in str(n).lower() for n in ops[0].get("notes") or []):
        ops[0]["notes"] = list(ops[0].get("notes") or []) + [m.group(0)]
    return data


def count_without_a_dish(data, speech, order):
    """"3 biji" (Bistro T61, 30 Dec) after a roti canai and a roti pisang was written as three more Roti Canai: they
    were asking for eggs. With several dishes on the order a bare count names none, so nothing is guessed."""
    said = hearing.words(speech)
    ops = data.get("ops") or []
    if len(said) == 2 and said[1] == "biji" and len(order or []) > 1 and len(ops) == 1 and ops[0].get("op") in ("add", "set_qty") \
            and _key(ops[0].get("item")) != _key(order[-1].get("name")):
        print(f"[Brain] '{speech}': a count with no dish, not written")
        data.update(ops=[], intent="unclear", answer=None)
    return data


def which_soup(data, speech, asked=None):
    """"saya nak order sup sup sup" (Signature T50, 30 Dec) was asked "Sup Sayur atau Susu Ais?"."""
    soups = [k for k in ("sup ayam", "sup daging", "sup sayur") if k in MENU]
    talk = {"eh", "saya", "aku", "nak", "mahu", "order", "ni", "boleh", "tak", "minta", "bagi", "satu", "1", "ada"}
    said = [w for w in hearing.words(speech) if w not in talk]
    ops = data.get("ops") or []                      # the AI may write every soup there is
    if any(o.get("op") != "add" or not str(o.get("item")).lower().startswith("sup ") for o in ops) \
            or len(soups) < 2 or not said or set(said) != {"sup"} or "sup ada" in str(asked or "").lower():
        return data
    names = [n.title() for n in soups]
    data.update(ops=[], unmatched=[], noise=[], intent="question", answer=None, answer_to_aisha=None, _ask="lauk",
                _ask_text=f"Sup ada {', '.join(names[:-1])} dan {names[-1]}. Nak yang mana?",
                _ask_ctx=f"Asked which soup, qty 1: {', '.join(soups)}. They now name one of these.")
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
    speech = what_aisha_said_is_not_an_order(speech)               # "murtabak kambing 12 dia kata ..."
    speech, alternatives = hearing.best_hearing(speech, alternatives)   # the reading that makes sense here
    first = [t for t in hearing.as_menu_words(hearing.words(speech)) if t not in _FILLER][:1]
    if asked and "nasi kandar" in str(asked).lower() and first and first[0] in _KANDAR_WORDS:
        speech = "nasi kandar " + speech                           # "ayam" answers "nasi kandar lauk apa?"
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
        if n and speech_guard.bad(n):
            print("[Brain] a note with a word that is not allowed was not written")
            continue                                  # a rude word, a drug, anything not halal: never on an order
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


def _line(key, qty, notes, said=None):
    """said: the customer's own name for it ("Nasi Kandar Ayam" for the menu's Nasi Ayam). Aisha and the
    customer's screen use it; the kitchen and the bill get the menu name."""
    line = {"name": key.title(), "qty": qty, "price": MENU[key]["price"], "modifiers": notes}
    if said:
        line["said"] = str(said).title()[:40]
    return line


def _find(order, key, last_touched=None):
    """Index of the order line for this item (latest one wins)."""
    hits = [i for i, l in enumerate(order) if str(l.get("name", "")).lower() == key]
    if not hits:
        return None
    if last_touched in hits:
        return last_touched
    return hits[-1]


_NOT = {"tak", "tidak", "jangan", "tanpa", "no", "without", "x", "takmo", "takmau", "taknak"}
_WANT = {"nak", "mahu", "mau", "want", "letak", "bubuh", "pakai", "with"}


def _core(note):
    """(said as not wanted?, what it is about): "ayam tak nak isi" -> (True, "ayam isi")."""
    w = str(note or "").lower().split()
    return any(x in _NOT for x in w), " ".join(x for x in w if x not in _NOT and x not in _WANT)


def _with_new_notes(old, new):
    """The line's notes with the new ones added. A new note that says the opposite of an old one takes its place
    ("ayam nak isi", then "ayam tak nak isi": only the last is kept)."""
    out = list(old)
    for n in new:
        neg, core = _core(n)
        if core:
            out = [o for o in out if not (_core(o)[1] == core and _core(o)[0] != neg)]
        if n not in out and not any(n in [p.strip() for p in str(o).split(",")] for o in out):
            out.append(n)                            # "untuk budak, tak pedas" has "tak pedas" already (Bistro T83, 25 Dec)
    return out[:MAX_NOTES_PER_LINE]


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
                order[idx]["modifiers"] = _with_new_notes(order[idx]["modifiers"], notes)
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
            said = op.get("said")
            same = next((i for i, l in enumerate(order)
                         if str(l["name"]).lower() == key and l["modifiers"] == notes
                         and str(l.get("said") or "").lower() == str(said or "").lower()), None)
            if same is not None:
                order[same]["qty"] += qty
                last = same
            else:
                order.append(_line(key, qty, notes, said))
                last = len(order) - 1
            changes.append({"kind": "added", "line": _line(key, qty, notes, said)})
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
                    line["modifiers"] = _with_new_notes(line["modifiers"], notes)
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
