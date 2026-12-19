"""Turn what a waiter or cashier said ("roti canai satu mi goreng satu bungkus") into bill lines.

Only the outlet's own menu (item names and their other names) is used, so it works for any restaurant.
Nothing is added by itself: the till shows what was heard and the person taps "Add to bill".

How it understands:
- spelling does not matter (mi / mee / mie, kuetiau / kuey teow, telor / telur, tea / teh ...);
- every dish is its own line, with its own count ("satu", "2") and its own "bungkus";
- only real cooking requests (kurang manis, tak pedas ...) become a note - never another dish;
- a dish it is not sure about is never guessed silently: the till shows "Did you mean" choices;
- the phone gives several guesses of what was said; the one that fits the menu best is used."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

NUMBERS = {
    "satu": 1, "one": 1, "dua": 2, "two": 2, "tiga": 3, "three": 3, "empat": 4, "four": 4,
    "lima": 5, "five": 5, "enam": 6, "six": 6, "tujuh": 7, "seven": 7, "lapan": 8, "eight": 8,
    "sembilan": 9, "nine": 9, "sepuluh": 10, "ten": 10,
}
AWAY = {"bungkus", "tapau", "tapao", "takeaway", "ikat", "away"}
FILLER = {"dan", "and", "lagi", "nak", "saya", "mau", "mahu", "bagi", "kasi", "please", "tolong", "yang", "with",
          "take", "bawa", "bawak", "balik", "pun", "ya", "ok", "okay", "order", "minta", "nk", "sama", "satunya",
          "untuk", "meja", "abang", "bang", "kak", "boss", "bos", "tu", "itu", "ni", "ini", "je", "sahaja", "saja"}
# words of a cooking request; only these can become a note on the item before
NOTE = {"kurang", "lebih", "tak", "tidak", "tanpa", "no", "less", "more", "extra", "tambah", "manis", "pedas", "gula",
        "garam", "susu", "sos", "cili", "sambal", "kuah", "banjir", "asing", "garing", "kering", "basah", "sedikit",
        "sikit", "banyak", "nak", "mau", "taknak", "taruh", "letak", "bawang", "sayur", "timun", "santan", "minyak",
        "suam", "panas", "sejuk", "ais", "kosong", "pekat", "cair", "kaw", "separuh", "masak", "potong", "campur"}
NOTE_START = {"kurang", "lebih", "tak", "tidak", "tanpa", "no", "less", "more", "extra", "tambah", "taknak", "asing",
              "banjir", "garing", "kering", "pekat", "cair", "kaw", "potong"}

# "tak nak sayur", "tanpa bawang", "kurang manis": the word after these is what to leave out or reduce,
# even when it is also the name of a dish (Sayur, Telur, Ais ...) - it is never a dish of its own
WITHOUT = {"tak", "tidak", "tanpa", "no", "jangan", "taknak", "takmau", "xnak", "kurang", "less", "without", "buang"}
WITHOUT_HELP = {"nak", "mau", "mahu", "nk", "taruh", "letak", "boh", "bubuh", "pakai", "ada", "payah", "usah", "perlu", "want"}
GENERIC = {"nasi", "air", "roti", "mee", "lauk", "kuih", "minuman", "makanan", "set"}

# one spelling for words people (and phones) write in many ways; used for the menu and for what was said
SPELL = {
    "mi": "mee", "mie": "mee", "me": "mee", "mihun": "bihun", "meehoon": "bihun", "beehoon": "bihun", "mehun": "bihun",
    "kue": "kuey", "kway": "kuey", "koay": "kuey", "kuih": "kuey", "kwey": "kuey", "tiau": "teow", "tiaw": "teow",
    "tiow": "teow", "teo": "teow", "tiao": "teow", "telor": "telur", "egg": "telur", "tea": "teh", "the": "teh",
    "te": "teh", "ice": "ais", "es": "ais", "iced": "ais", "hot": "panas", "coffee": "kopi", "kopie": "kopi",
    "chapati": "capati", "chappathi": "capati", "chappati": "capati", "capathi": "capati", "cepati": "capati",
    "thosai": "tosai", "tose": "tosai", "dosa": "tosai", "dosai": "tosai", "tosei": "tosai", "nan": "naan",
    "magi": "maggi", "megi": "maggi", "maggie": "maggi", "meggi": "maggi", "neskafe": "nescafe", "nescaffe": "nescafe",
    "chanai": "canai", "cane": "canai", "chenai": "canai", "prata": "canai", "tarek": "tarik", "tarik": "tarik",
    "syrup": "sirap", "sirup": "sirap", "lime": "limau", "biryani": "briyani", "biriyani": "briyani",
    "beriani": "briyani", "briani": "briyani", "nasik": "nasi", "tomyum": "tomyam", "tandori": "tandoori",
    "haliya": "halia", "barley": "barli", "laici": "lychee", "milow": "milo", "mailo": "milo", "horlick": "horlicks",
    "cheez": "cheese", "keju": "cheese", "sardine": "sardin", "murtabah": "murtabak", "martabak": "murtabak",
    "ayem": "ayam", "chicken": "ayam", "kosong": "kosong", "o": "o", "oh": "o", "kueh": "kuey", "pataya": "pattaya",
    "kampong": "kampung", "ladna": "ladna", "jus": "juice", "oren": "orange", "epal": "apple", "air": "air",
}
JOINED = {"kuetiau": ("kuey", "teow"), "kueytiau": ("kuey", "teow"), "kueyteow": ("kuey", "teow"), "kwetiau": ("kuey", "teow"),
          "kuetiaw": ("kuey", "teow"), "kotiau": ("kuey", "teow"), "tehtarik": ("teh", "tarik"), "teho": ("teh", "o"),
          "kopio": ("kopi", "o"), "rotichanai": ("roti", "canai"), "nasigoreng": ("nasi", "goreng"),
          "meegoreng": ("mee", "goreng"), "migoreng": ("mee", "goreng"), "tomyam": ("tomyam",), "tom": ("tom",)}


# everyday names for a dish; used only when the outlet has no item with exactly that name
ALSO = {("roti", "canai"): [("roti", "kosong"), ("roti", "biasa")], ("teh", "o", "ais"): [("teh", "o", "ais")],
        ("air", "kosong"): [("air", "putih"), ("ais", "kosong"), ("sky", "juice")], ("telur", "mata"): [("telur", "mata", "kerbau")],
        ("nasi", "putih"): [("nasi", "kosong")], ("teh", "tarik"): [("teh", "susu")], ("milo", "ais"): [("milo", "sejuk")]}


def words(text: str) -> list[str]:
    """Lower-case words in one agreed spelling."""
    out = []
    for w in re.findall(r"[a-z0-9]+", str(text or "").lower().replace("-", " ")):
        if w in JOINED:
            out.extend(JOINED[w])
        else:
            out.append(SPELL.get(w, w))
    return out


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
    have = {w for w, _ in out}
    for w, it in list(out):
        for other in ALSO.get(w, ()):
            if other not in have:
                out.append((other, it))
                have.add(other)
    out.sort(key=lambda x: -len(x[0]))                  # longest name first: "teh tarik ais" before "teh tarik"
    return out


def _guess(phrase: list[str], names) -> tuple[object | None, list]:
    """A dish said in a way that is not exactly on the menu.
    Returns (the one item it must be, or None) and up to 5 items it could be."""
    said = set(phrase)
    joined = "".join(phrase)
    for plain in ("biasa", "kosong"):                   # "tosai" alone is Tosai Biasa
        for w, it in names:
            if w == tuple(phrase) + (plain,):
                return it, [it]
    scored: dict[int, tuple[float, object]] = {}
    for w, it in names:
        have = set(w)
        covers = said <= have                           # every word said is in this name: "nasi lemak" -> Nasi Lemak Biasa
        ratio = SequenceMatcher(None, joined, "".join(w)).ratio()
        shared = len(said & have) / max(len(said), 1)
        score = max(ratio, 0.55 + 0.4 * len(said) / len(w) if covers else 0) + 0.1 * shared
        if covers or ratio >= 0.5 or shared >= 0.5:
            if id(it) not in scored or score > scored[id(it)][0]:
                scored[id(it)] = (score, it)
    ranked = sorted(scored.values(), key=lambda x: -x[0])
    if not ranked:
        return None, []
    best = ranked[0]
    clear = len(ranked) == 1 or best[0] - ranked[1][0] >= 0.08
    sure = best[0] >= 0.88 and clear
    return (best[1] if sure else None), [it for _, it in ranked[:5]]


def _parse(text: str, names) -> dict:
    toks = words(text)
    # 1. tag every word: a menu item (longest match), a number, "bungkus", a request word, or something else
    seq: list[list] = []
    i = 0
    count = lambda w: w in NUMBERS or w.isdigit()
    alone = {w[0] for w, _ in names if len(w) == 1}     # a dish with a one-word name (Sayur) said after a request is a dish
    while i < len(toks):
        if toks[i] in WITHOUT and any(x[0] in ("item", "phrase") for x in seq):
            j = i + 1
            while j < len(toks) and toks[j] in WITHOUT_HELP:
                j += 1
            if j < len(toks) and not count(toks[j]) and toks[j] not in AWAY:
                j += 1                                   # the thing itself: sayur, bawang, manis, pedas ...
                while j < len(toks) and toks[j] in NOTE and toks[j] not in WITHOUT and not count(toks[j]) and toks[j] not in alone:
                    j += 1
                seq.append(["note", " ".join(toks[i:j])])
                i = j
                continue
        hit = None
        for w, it in names:
            n = len(w)
            if hit and n < hit[0]:
                break
            span = toks[i:i + n]
            in_order = len(span) == n and all(_same(span[k], w[k]) for k in range(n))
            # "teh o ais limau" for Teh O Limau Ais: the same words in another order
            any_order = n > 1 and not in_order and len(span) == n and sorted(span) == sorted(w)
            if in_order or any_order:
                exact = tuple(span) == w
                if not hit or (exact and not hit[2]):
                    hit = (n, it, exact)
        t = toks[i]
        # "satu" / "2" alone is a count, even if the menu has an item with a number in its name
        if hit and not (hit[0] == 1 and (t in NUMBERS or t.isdigit())):
            seq.append(["item", hit[1], list(toks[i:i + hit[0]])])
            i += hit[0]
            continue
        if t.isdigit() and 0 < int(t) < 100:
            seq.append(["num", int(t)])
        elif t in NUMBERS:
            seq.append(["num", NUMBERS[t]])
        elif t in AWAY:
            seq.append(["away"])
        elif t in FILLER:
            pass
        elif seq and seq[-1][0] == "phrase":
            seq[-1][1].append(t)
        else:
            seq.append(["phrase", [t]])
        i += 1

    # 2. a run of other words is a cooking request for the dish before it, or a dish said another way
    out: list[list] = []
    covered = lambda ws: [it for w, it in names if set(ws) <= set(w)]
    skip = False
    for n, s in enumerate(seq):
        if skip:
            skip = False
            continue
        if s[0] != "phrase":
            out.append(["item", s[1]] if s[0] == "item" else s)
            continue
        ws = s[1]
        after_dish = bool(out) and out[-1][0] in ("item", "maybe", "num", "away", "note") and any(x[0] in ("item", "maybe") for x in out)
        if after_dish and all(w in NOTE for w in ws):
            out.append(["note", " ".join(ws)])
            continue
        # a word left beside a dish that is really one longer dish: "sirap" + Bandung = Sirap Bandung Ais
        nxt = seq[n + 1] if n + 1 < len(seq) else None
        if nxt and nxt[0] == "item" and covered(ws + nxt[2]):
            ws, skip = ws + nxt[2], True
        elif nxt and nxt[0] == "item" and len(ws) == 1 and ws[0] in GENERIC:
            continue                                     # "nasi briyani ayam" where the menu says Briyani Ayam
        elif seq[n - 1][0] == "item" and n and out and out[-1][0] == "item" and not any(w in NOTE_START for w in ws) and covered(seq[n - 1][2] + ws):
            out.pop()
            ws = seq[n - 1][2] + ws
        # a request at the end of a dish that is not on the menu as said: "mee goreng basah tak pedas"
        cut = len(ws)
        for k in range(1, len(ws)):
            if ws[k] in NOTE_START and all(w in NOTE for w in ws[k:]):
                cut = k
                break
        item, could_be = _guess(ws[:cut], names)
        out.append(["item", item, True] if item else ["maybe", " ".join(ws[:cut]), could_be])
        if cut < len(ws):
            out.append(["note", " ".join(ws[cut:])])

    # 3. give each number, "bungkus" and request to its dish. A number right after a dish is that dish's
    #    count ("teh tarik dua") unless that dish already had its count in front ("dua teh tarik satu roti")
    lines: list[dict] = []
    pending_qty, pending_away, last = None, False, None
    for k, s in enumerate(out):
        kind = s[0]
        if kind in ("item", "maybe"):
            ln = {"qty": None, "front": False, "away": pending_away, "note": ""}
            if kind == "item":
                ln["item"], ln["guessed"] = s[1], len(s) > 2 and s[2] is True
            else:
                ln["said"], ln["could_be"] = s[1], s[2]
            if pending_qty is not None:
                ln["qty"], ln["front"] = pending_qty, True
            pending_qty, pending_away = None, False
            lines.append(ln)
            last = ln
        elif kind == "num":
            nxt = out[k + 1][0] if k + 1 < len(out) else None
            prev = out[k - 1][0] if k else None
            if last and last["qty"] is None and prev in ("item", "maybe", "away", "note") and not (nxt in ("item", "maybe") and last["front"]):
                last["qty"] = s[1]
            else:
                pending_qty = s[1]
        elif kind == "away":
            prev = out[k - 1][0] if k else None
            if last and prev in ("item", "maybe", "num", "note"):
                last["away"] = True
            else:
                pending_away = True
        elif kind == "note" and last:
            last["note"] = (last["note"] + " " + s[1]).strip()

    brief = lambda it: {"item_id": it.id, "name": it.name, "sold_out": bool(it.sold_out)}
    return {
        "text": text,
        "lines": [{**brief(ln["item"]), "qty": ln["qty"] or 1, "takeaway": ln["away"], "note": ln["note"], "guessed": ln["guessed"]}
                  for ln in lines if "item" in ln],
        "unsure": [{"said": ln["said"], "qty": ln["qty"] or 1, "takeaway": ln["away"], "note": ln["note"],
                    "could_be": [brief(it) for it in ln["could_be"]]} for ln in lines if "said" in ln],
    }


def hear(texts, items) -> dict:
    """texts: what the phone thinks was said - one string, or several guesses, best first."""
    if isinstance(texts, str):
        texts = [texts]
    texts = [str(t)[:500] for t in texts if str(t or "").strip()][:6]
    names = _names([i for i in items if i.active])
    best, best_score = None, None
    for n, t in enumerate(texts or [""]):
        r = _parse(t, names)
        sure = sum(1 for ln in r["lines"] if not ln["guessed"])
        score = 3 * sure + 2 * (len(r["lines"]) - sure) - 3 * len(r["unsure"]) - 0.1 * n
        if best is None or score > best_score:
            best, best_score = r, score
    return best
