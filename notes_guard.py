"""
Nothing the customer asked for may be lost.

The AI reads the sentence (brain.py). This module then checks, with plain
code, that every request of a common shape that was actually said -
"kurang manis", "tak nak ais", "bawang sikit", "kuah asing", "garing" -
ended up written on the order. A request the AI dropped is written onto the
item it was said after, in the customer's own words.
"""
import hearing
from order_engine import MENU

_NEG2 = {"tak nak", "tak mahu", "tak payah", "jangan letak", "jangan bagi", "jangan taruh"}
_NEG1 = {"taknak", "tanpa", "jangan", "no", "without"}
_MORE = {"kurang", "lebih", "extra", "tambah", "less", "more"}
_AFTER = {"sikit", "sedikit", "lebih", "banyak", "asing", "kurang", "separuh"}
_STRONG = {"garing", "banjir", "bungkus", "tapau", "pedas", "kaw", "pekat", "cair", "lembik", "crispy", "kosong"}
_BOOST = {"banyak", "sangat", "langsung", "sikit", "lebih", "gila", "kurang"}
# after "tak nak" / "kurang" / "tambah" these are not the thing being asked about
_NOT_OBJECT = hearing.NUMBER_WORDS | {
    "la", "lah", "dah", "tu", "itu", "ni", "yang", "pun", "je", "ya", "lagi", "apa", "bagi", "kasi", "saya",
    "order", "ada", "jadi", "nak", "mahu", "lupa", "minum", "makan", "dulu", "semua", "tak", "ke", "kan",
    "dengan", "dan", "sama", "tapi", "kalau", "boleh", "satu", "air", "orang", "terima", "kasih",
    "siap", "sampai", "datang", "tunggu", "bayar", "tahu", "faham", "dengar", "cakap", "pergi", "balik", "duduk",
    "suka", "lama", "cepat", "pasti", "sure", "ambil", "tengok", "jumpa", "kena", "sempat", "habis", "cukup",
}
# things a remark is normally about; needed before a remark is written with no help from the AI at all
_FOODISH = {
    "manis", "gula", "ais", "pedas", "cili", "cilli", "sambal", "bawang", "sayur", "telur", "kuah", "kicap", "sos",
    "garam", "minyak", "susu", "taugeh", "timun", "kacang", "daging", "ayam", "ikan", "udang", "sotong", "nasi",
    "mee", "cheese", "mayo", "limau", "halia", "santan", "tomato", "kobis", "sawi", "biji", "tulang", "kulit",
    "lemak", "kari", "dal", "dhal", "lada", "belacan", "cendawan", "planta", "butter", "kaya", "madu", "straw",
    "sweet", "sugar", "ice", "spicy", "onion", "egg", "chili", "chilli", "sauce", "gravy", "vegetable",
} | _STRONG
_CARRIER = {"kuah", "sambal", "sos", "air", "telur", "nasi"}      # "kuah kari asing": keep both words
_NOT_SUBJECT = _NOT_OBJECT | _MORE | {"tak", "nak", "manis", "biasa"}
# for these the item itself may carry the request ("tambah telur" -> telur mata, "nasi lemak bungkus")
_ITEM_MAY_CARRY = {"tambah", "extra", "bungkus", "tapau", "kosong"}


def _item_starts(tokens, j, heard_starts, on_order=()):
    """Do the words from j on name a menu item (so this is ordering or cancelling, not a remark)?
    Some menus sell an ingredient on its own ("sayur", "limau", "halia"): after "tak nak" / "kurang" that
    one word is a remark about the dish ("maggi goreng tak nak sayur") unless it is on the order itself."""
    if j in heard_starts:
        return True
    for k in range(4, 0, -1):
        if j + k <= len(tokens):
            name = " ".join(hearing.as_menu_words(tokens[j:j + k]))
            if name in MENU and not (k == 1 and name in _FOODISH and name not in on_order):
                return True
    return False


def requests(speech, on_order=()):
    """Requests of a common shape in the transcript: [(position, text, key word, trigger)].
    on_order: names of the items already ordered (an ingredient that is itself ordered can be cancelled)."""
    t = hearing.words(speech)
    heard_starts = set()
    joined = " ".join(t)
    for heard, _ in hearing.hints(speech):
        at = joined.find(heard)
        if at >= 0:
            heard_starts.add(joined[:at].count(" "))
    out, used, i = [], set(), 0
    while i < len(t):
        two = " ".join(t[i:i + 2])
        neg = 2 if two in _NEG2 else 1 if t[i] in _NEG1 else 0
        if neg and i + neg < len(t):
            j = i + neg
            if t[j] not in _NOT_OBJECT and not _item_starts(t, j, heard_starts, on_order):
                end = j + 1
                starts_next = end + 1 < len(t) and t[end] in _MORE and t[end + 1] not in _NOT_OBJECT \
                    and t[end + 1] not in _AFTER          # "tak nak sayur, kurang pedas": two requests
                if end < len(t) and t[end] in _BOOST and not starts_next:
                    end += 1
                out.append((i, " ".join(t[i:end]), t[j], "neg"))
                used.update(range(i, end))
                i = end
                continue
        if t[i] in _MORE and i + 1 < len(t) and i not in used:
            j = i + 1
            if t[j] not in _NOT_OBJECT and t[j] not in _AFTER and not _item_starts(t, j, heard_starts, on_order):
                out.append((i, " ".join(t[i:j + 1]), t[j], t[i]))
                used.update((i, j))
                i = j + 1
                continue
        doubled = i + 1 < len(t) and t[i + 1] == t[i]         # "kurang-kurang manis": the next one carries it
        if t[i] in _AFTER and i > 0 and i not in used and (i - 1) not in used and t[i - 1] not in _NOT_SUBJECT \
                and not doubled:
            if t[i - 1] in _STRONG:
                out.append((i - 1, " ".join(t[i - 1:i + 1]), t[i - 1], t[i - 1]))
            else:
                start = i - 2 if i >= 2 and t[i - 2] in _CARRIER and (i - 2) not in used else i - 1
                out.append((start, " ".join(t[start:i + 1]), t[i - 1], "after"))
                used.add(start)
            used.update((i - 1, i))
            i += 1
            continue
        if t[i] in _STRONG and i not in used and not (i + 1 < len(t) and t[i + 1] in _AFTER):
            end = i + 2 if i + 1 < len(t) and t[i + 1] == "gila" else i + 1
            out.append((i, " ".join(t[i:end]), t[i], t[i]))
            used.update(range(i, end))
            i = end
            continue
        i += 1
    return out


def _where(tokens, name, hints_by_item):
    """Position in the transcript where this menu item was said, or None."""
    want = hearing.words(name)
    norm = hearing.as_menu_words(tokens)
    for src in (tokens, norm):
        for i in range(len(src) - len(want) + 1):
            if src[i:i + len(want)] == want:
                return i if src is tokens else min(i, len(tokens) - 1)
    heard = hints_by_item.get(name)
    if heard:
        at = " ".join(tokens).find(heard)
        if at >= 0:
            return " ".join(tokens)[:at].count(" ")
    return None


def keep_requests(data, speech, order):
    """Write back any common-shaped request that was said but is nowhere in the AI's result."""
    ops = data.get("ops") or []
    if any(o.get("op") in ("remove", "clear") for o in ops):
        return data                                   # cancelling: their words describe what goes
    if data.get("intent") in ("question", "recommend", "greeting", "thanks"):
        return data
    item_ops = [o for o in ops if o.get("op") in ("add", "note", "set_qty", "replace")]
    if not item_ops and (data.get("answer_to_aisha") or not order):
        return data                                   # an answer to Aisha, or nothing to write it on
    said = requests(speech, {str(l.get("name", "")).lower() for l in order or []})
    if not said:
        return data

    notes_text = " ".join(str(n).lower() for o in item_ops for n in (o.get("notes") or []))
    notes_text += " " + str(data.get("order_note") or "").lower()
    notes_text += " " + " ".join(str(u).lower() for u in data.get("unmatched") or [])
    notes_text += " " + " ".join(str(m).lower() for l in order or [] for m in (l.get("modifiers") or []))
    names_text = " ".join(str(o.get("with") or o.get("item") or "").lower() for o in item_ops)
    # "air kosong cepat sikit" with air kosong on the order: "kosong" is the drink's own name, said again
    whole = " ".join(hearing.as_menu_words(hearing.words(speech)))
    names_text += " " + " ".join(n for n in (str(l.get("name", "")).lower() for l in order or []) if n and n in whole)

    tokens = hearing.words(speech)
    hints_by_item = {name: heard for heard, name in hearing.hints(speech)}
    spots = []
    for o in item_ops:
        name = str(o.get("with") if o.get("op") == "replace" else o.get("item") or "").lower()
        spots.append((_where(tokens, name, hints_by_item), o))

    kept = []
    for pos, text, key, trigger in said:
        if key in notes_text or (trigger in _ITEM_MAY_CARRY and key in names_text):
            continue
        if text in notes_text:
            continue
        if item_ops:
            before = [(p, o) for p, o in spots if p is not None and p <= pos]
            target = max(before, key=lambda x: x[0])[1] if before else item_ops[-1] if len(item_ops) == 1 \
                else next((o for p, o in spots if p is not None), item_ops[-1])
        else:
            if key not in _FOODISH:
                continue                              # the AI saw no order here: only clear food remarks count
            target = {"op": "note", "item": str(order[-1].get("name", "")).lower(), "notes": []}
            ops.append(target)
            item_ops.append(target)
            spots.append((None, target))
        if pos > 0 and tokens[pos - 1] in hearing.NUMBER_WORDS and int(target.get("qty") or 1) >= 2:
            text = tokens[pos - 1] + " " + text          # "dua teh ais, satu kurang manis"
        target["notes"] = list(target.get("notes") or []) + [text]
        notes_text += " " + text
        kept.append(text)
        if len(kept) >= 4:
            break
    if kept:
        data["ops"] = ops
        data["_kept"] = kept
        if data.get("intent") in ("unclear", "other", None):
            data["intent"] = "order"
    return data


# said after a drink, these describe it; "ais" / "panas" among them choose the iced or hot drink
_DRINK_WORDS = {"ais", "panas", "suam", "kosong", "kaw", "pekat", "cair", "tarik", "kurang", "manis", "lebih", "sikit",
                "tak", "nak", "gula", "susu", "besar", "kecil", "o", "c"} | hearing.NUMBER_WORDS


_REMARK_BEFORE = {"tak", "nak", "taknak", "kurang", "lebih", "sikit", "tanpa", "jangan", "banyak", "tambah", "extra"}
_REMARK_AFTER = {"sikit", "lebih", "banyak", "asing", "kurang", "separuh", "je", "sahaja"}


def temperature(words):
    """("ais" | "panas" | None, the other words) - the word counts as the drink's temperature only when it is
    not part of a remark such as "tak nak ais" or "ais sikit"."""
    for i, w in enumerate(words):
        if w in ("ais", "panas") and not (i > 0 and words[i - 1] in _REMARK_BEFORE) \
                and not (i + 1 < len(words) and words[i + 1] in _REMARK_AFTER):
            return w, words[:i] + words[i + 1:]
    return None, list(words)


def cancel_kept(data, speech, order):
    """"eh tak jadi teh ais, bagi air suam" - the cancelled item must leave the order even if the AI
    only added the new one."""
    tokens = hearing.as_menu_words(hearing.words(speech))
    ops = data.get("ops") or []
    on_order = {str(l.get("name", "")).lower() for l in order or []}
    if not on_order or any(o.get("op") == "clear" for o in ops):
        return data
    touched = {str(o.get(f) or "").lower() for o in ops for f in ("item", "with")}
    for i in range(len(tokens)):
        two = " ".join(tokens[i:i + 2])
        n = 2 if two in ("tak jadi", "tak mahu", "tak nak") else 1 if tokens[i] in ("cancel", "batal", "batalkan", "buang") else 0
        if not n:
            continue
        for k in range(5, 0, -1):
            name = " ".join(tokens[i + n:i + n + k])
            if name in on_order and name not in touched:
                if any(name != other and other.startswith(name + " ") for other in MENU
                       if " ".join(tokens[i + n:i + n + len(other.split())]) == other):
                    break                             # a longer menu name starts here: not this item
                print(f"[Guard] '{two if n == 2 else tokens[i]} {name}' was said: removing {name}")
                ops.insert(0, {"op": "remove", "item": name, "qty": None})
                touched.add(name)
                break
    data["ops"] = ops
    return data


def temperature_kept(data, speech):
    """"teh c kosong ais" written as plain "teh c": the "ais" said after the drink is never lost.
    The iced / hot menu item is used when there is one, otherwise it is written as a note."""
    tokens = hearing.as_menu_words(hearing.words(speech))
    ops = [o for o in data.get("ops") or [] if o.get("op") in ("add", "replace")]
    if not ops or not ({"ais", "panas"} & set(tokens)):
        return data
    name_of = lambda o: str(o.get("with") if o.get("op") == "replace" else o.get("item") or "").lower()
    spans = []
    for o in ops:
        want = hearing.words(name_of(o))
        at = next((i for i in range(len(tokens) - len(want) + 1) if want and tokens[i:i + len(want)] == want), None)
        spans.append((at, at + len(want) if at is not None else None, o))
    taken = {i for a, b, _ in spans if a is not None for i in range(a, b)}
    for a, b, o in spans:
        name = name_of(o)
        if MENU.get(name, {}).get("category") != "drink" or {"ais", "panas"} & set(name.split()):
            continue
        field = "with" if o.get("op") == "replace" else "item"
        moved = False
        for idx, n in enumerate(list(o.get("notes") or [])):      # the AI parked it in a note: "kosong ais"
            temp, rest = temperature(hearing.words(str(n)))
            if temp and f"{name} {temp}" in MENU:
                print(f"[Guard] '{name}' with note '{n}': using '{name} {temp}'")
                o[field] = f"{name} {temp}"
                o["notes"] = [x for k, x in enumerate(o["notes"]) if k != idx] + ([" ".join(rest)] if rest else [])
                moved = True
                break
        if moved or a is None:
            continue
        j = b
        while j < len(tokens) and j not in taken and tokens[j] in _DRINK_WORDS:
            word = tokens[j]
            if word in ("ais", "panas"):
                if j > b and tokens[j - 1] in ("nak", "kurang", "lebih", "tak", "sikit"):
                    break                             # "tak nak ais", "kurang ais": a remark, not the iced drink
                notes = [str(n).lower() for n in o.get("notes") or []]
                if any(word in n.split() for n in notes):
                    break
                if f"{name} {word}" in MENU:
                    print(f"[Guard] '{name}' was said with '{word}': using '{name} {word}'")
                    o[field] = f"{name} {word}"
                elif word == "ais":
                    print(f"[Guard] '{name}' was said with 'ais': written as a note")
                    o["notes"] = list(o.get("notes") or []) + ["ais"]
                break
            j += 1
    return data


# asked for with a dish, never ordered on their own: "kuah kari campur dal", "sambal lebih", "sos cili"
_SIDE = {"kuah", "sambal", "kicap", "sos", "sauce", "cili", "chili", "chilli", "gravy", "mayo", "mayonis",
         "mayonnaise", "garam", "gula", "bawang", "timun", "straw", "ais", "lada"}
# "roti kosong tiga bungkus kari ikan" (Bistro T15, 20 Dec): a curry said with a roti, tosai or rice is the gravy
# poured on it, never "not on the menu" - but only when it goes with such a dish
_CURRY = {"kari", "kare", "curry", "dal", "dhal", "dhall", "kurma"}
_BREAD = {"roti", "tosai", "thosai", "capati", "chapati", "chappathi", "appam", "naan", "nan", "nasi", "putu",
          "idiappam", "uthappam", "uttapam", "murtabak", "puri", "poori", "chanai", "canai"}


def _gravy_misplaced(words, target):
    if words[0] not in _CURRY or words[0] in _SIDE:
        return False
    name = str(target.get("with") if target.get("op") == "replace" else target.get("item") or "").lower()
    return not set(name.split()) & _BREAD


def sides_are_notes(data, speech, order):
    """A "food not on the menu" that is really a side request ("kuah kari campur dal") is written
    on the dish it was said with - never answered with "tak ada dalam menu"."""
    left, moved = [], []
    ops = data.get("ops") or []
    item_ops = [o for o in ops if o.get("op") in ("add", "note", "set_qty", "replace")]
    tokens = hearing.words(speech)
    said = " ".join(tokens)
    hints_by_item = {name: heard for heard, name in hearing.hints(speech)}
    for u in data.get("unmatched") or []:
        w = hearing.words(u)
        if not w or (w[0] not in _SIDE and w[0] not in _CURRY) or len(w) > 6 or " ".join(hearing.as_menu_words(w)) in MENU:
            left.append(u)
            continue
        text = " ".join(w)
        at = said.find(text)
        pos = said[:at].count(" ") if at >= 0 else len(tokens)
        target = None
        if item_ops:
            spots = []
            for o in item_ops:
                name = str(o.get("with") if o.get("op") == "replace" else o.get("item") or "").lower()
                spots.append((_where(tokens, name, hints_by_item), o))
            before = [(p_, o) for p_, o in spots if p_ is not None and p_ <= pos]
            target = max(before, key=lambda x: x[0])[1] if before else item_ops[-1]
        elif order:
            target = {"op": "note", "item": str(order[-1].get("name", "")).lower(), "notes": []}
            if not _gravy_misplaced(w, target):
                ops.append(target)
                item_ops.append(target)
        if target is not None and _gravy_misplaced(w, target):
            target = None                             # "kari ayam" alone, or with a drink: not a gravy
        if target is None:
            left.append(u)
            continue
        have = " ".join(str(n).lower() for n in target.get("notes") or [])
        if text not in have:
            target["notes"] = list(target.get("notes") or []) + [text]
        moved.append(text)
    if moved:
        data["ops"] = ops
        data["unmatched"] = left
        print(f"[Guard] side requests written as notes, not 'not on the menu': {moved}")
        if data.get("intent") in ("unclear", "other", None):
            data["intent"] = "order"
    return data


_FILLER = {"senarai", "china", "cina", "sana", "saya", "nak", "aku", "kami", "bagi", "order", "tolong", "please",
           "kak", "bang", "boss", "bos", "dik", "eh", "ah", "em", "emm", "hmm", "ok", "okay", "ya", "la", "lah"}


def real_unmatched(items, speech=""):
    """Only real foods that are not on the menu - not filler words, not things that are on the menu, and not
    noise the phone wrote down ("sublu devil"): Aisha does not say "tak ada dalam menu" about noise."""
    out = []
    for u in items or []:
        w = hearing.words(u)
        if not w or all(x in _FILLER or x in hearing.NUMBER_WORDS for x in w):
            continue
        if " ".join(hearing.as_menu_words(w)) in MENU:
            continue
        if not hearing.food_like(u, speech):
            print(f"[Noise] '{u}' is not a food and matches nothing: not announced")
            continue
        out.append(str(u))
    return out
