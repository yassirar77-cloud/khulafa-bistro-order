"""Aisha never says, shows or writes down a rude word, an illegal drug or anything that is not halal.

One last check on every reply before it leaves the server: whatever the AI or the
customer's own words put into a reply, a sentence that holds such a word is replaced
by a polite fixed line, and such words never reach an order note (the cashier screen,
the kitchen or Telegram). Menu names are never touched: the whole menu is halal.
"""
from __future__ import annotations

import re

# Not halal (food and drink). Whole words only, so "rumah", "biri", "hamper" are safe.
NOT_HALAL = [
    "babi", "khinzir", "pork", "porky", "bacon", "ham", "lard", "pepperoni", "salami", "prosciutto",
    "char siew", "char siu", "charsiew", "charsiu", "siew yuk", "siu yuk", "lap cheong", "lapcheong",
    "bak kut teh", "bakkutteh", "chashu",
    "arak", "tuak", "todi", "toddy", "samsu", "beer", "bir", "wine", "wain", "whisky", "whiskey",
    "brandy", "vodka", "rum", "tequila", "champagne", "cognac", "soju", "sake", "liquor", "likur",
    "alcohol", "alkohol", "beralkohol", "mabuk", "anjing", "katak", "biawak",
]

# Rude words (Malay, English, Hokkien/Cantonese slang used in Malaysia).
RUDE = [
    "puki", "pukimak", "pukima", "pukinamak", "kimak", "pantat", "pepek", "burit", "jubur",
    "butoh", "kote", "konek", "lancau", "lanjiao", "lan jiao", "cibai", "chibai", "ci bai",
    "kanina", "kanineh", "kaninah", "kanasai", "pundek", "sundal", "jalang", "pelacur", "lonte",
    "bangsat", "keparat", "celaka", "sial", "setan", "syaitan", "haram jadah", "haramjadah",
    "lahanat", "laknat", "bodoh", "bangang", "bengap", "bebal", "bahlul", "tolol", "goblok",
    "bongok", "sialan", "mampus", "bangkai", "lucah", "seks", "sex",
    "fuck", "fucking", "fucker", "fucked", "motherfucker", "fck", "fk", "wtf", "stfu",
    "shit", "bullshit", "bitch", "bastard", "asshole", "arsehole", "dick", "pussy", "cunt",
    "slut", "whore", "nigga", "nigger", "retard", "idiot", "stupid", "damn",
]

# More rude words and slurs heard in Malaysia (whole words only).
RUDE += [
    "bodo", "bengong", "sengal", "siot", "barua", "gampang", "lahabau", "hanat", "celake", "cilake", "cibei",
    "lanjiau", "kotek", "pelir", "pele", "tetek", "kopek", "bontot", "telanjang", "bogel", "porn", "porno",
    "rogol", "rape", "horny", "sangap", "boobs", "tits", "penis", "vagina", "ass", "piss", "wanker", "crap",
    "kurang ajar", "anak haram", "kepala bapak", "kepala hotak", "hotak", "mak kau", "bapak kau", "pukimak kau",
    "keling", "paria", "pariah", "hamjadah",
]

# Illegal drugs and other things that must never be put in food or a drink - not said, shown or written down.
# ("ais" / "ice", "batu", "coke" and "cendawan" are drinks and dishes here, so only the clear names are listed.)
ILLEGAL = [
    "ganja", "dadah", "marijuana", "mariyuana", "cannabis", "kanabis", "weed", "hashish", "syabu", "shabu", "sabu sabu",
    "heroin", "kokain", "cocaine", "kokaina", "ketum", "kratom", "ecstasy", "ekstasi", "meth", "methamphetamine",
    "amphetamine", "amfetamin", "morfin", "morphine", "opium", "candu", "lsd", "ketamin", "ketamine", "fentanyl",
    "eramin", "erimin", "pil kuda", "pil khayal", "magic mushroom", "cendawan ajaib", "narkotik", "narcotic", "drugs",
    "drug", "mdma", "kodein", "codeine", "fit dadah",
    "racun", "poison", "toxic", "toksik", "ludah", "ludahkan", "spit", "kencing", "urine", "pee", "tahi", "najis",
    "muntah", "vomit", "kahak", "hingus", "bunuh",
]

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s", "!": "i"})


def _norm(text: str) -> str:
    t = str(text or "").lower().translate(_LEET)
    t = re.sub(r"(.)\1{2,}", r"\1", t)          # "fuuuuck" -> "fuck", "babiii" -> "babi"
    t = re.sub(r"[^a-z\s]+", " ", t)
    return " " + re.sub(r"\s+", " ", t).strip() + " "


def _pattern(words):
    alts = sorted({re.escape(w) for w in words}, key=len, reverse=True)
    # a word on its own, or with a Malay particle stuck on: "babinya", "bodohlah"
    return re.compile(r" (?:" + "|".join(alts) + r")(?:nya|lah|kah|la|s)? ")


_NOT_HALAL_RE = _pattern(NOT_HALAL)
_RUDE_RE = _pattern(RUDE)
_ILLEGAL_RE = _pattern(ILLEGAL)
_NOT_RUDE_INSIDE = ("shiitake", "shitake")          # a mushroom
_INSIDE_RE = re.compile(r"^f+k+(?:ing|in|er|ed)?$|f+[u*]*c+k+|f+[u*]+k+|sh+[i*]+t+|b+[i*]+t+c+h+|c+[u*]+n+t+")   # "f*ck", "fking", "shithead"

SORRY = "Maaf, itu tak ada dalam menu kami."
HALAL = "Semua makanan dan minuman kami halal."


def kind(text) -> str | None:
    """'not_halal', 'rude', 'illegal' or None."""
    n = _norm(text)
    if _ILLEGAL_RE.search(n):
        return "illegal"
    raw = str(text or "").lower().translate(_LEET).replace("!", "i").split()
    if _RUDE_RE.search(n) or any(_INSIDE_RE.search(w) and not w.startswith(_NOT_RUDE_INSIDE)
                                         for w in (re.sub(r"[^a-z*]", "", w) for w in raw)):
        return "rude"
    if _NOT_HALAL_RE.search(n):
        return "not_halal"
    return None


def bad(text) -> bool:
    return kind(text) is not None


def clean_text(text):
    """Every sentence with a bad word becomes a polite fixed line; the rest stays as it was."""
    if not isinstance(text, str) or not text or not bad(text):
        return text
    out, halal_said = [], False
    for s in re.split(r"(?<=[.!?])\s+", text.strip()):
        k = kind(s)
        if k is None:
            out.append(s)
            continue
        line = SORRY
        if k == "not_halal" and not halal_said:
            line, halal_said = f"{SORRY} {HALAL}", True
        if not out or out[-1] != line:
            out.append(line)
    return " ".join(out)


def clean_items(items):
    """Drop notes with bad words, and any line whose name has one (never a menu name)."""
    if not isinstance(items, list):
        return items
    out = []
    for i in items:
        if not isinstance(i, dict):
            out.append(i)
            continue
        if bad(i.get("name")):
            continue
        i = dict(i)
        if isinstance(i.get("modifiers"), list):
            i["modifiers"] = [m for m in i["modifiers"] if not bad(m)]
        elif isinstance(i.get("modifiers"), str) and bad(i["modifiers"]):
            i["modifiers"] = []
        if isinstance(i.get("note"), str) and bad(i["note"]):
            i["note"] = None
        out.append(i)
    return out


def clean_reply(result):
    """The last step before a reply leaves the server."""
    if not isinstance(result, dict):
        return result
    r = dict(result)
    for f in ("text", "speak", "reply", "message", "question"):
        if isinstance(r.get(f), str):
            r[f] = clean_text(r[f])
    if isinstance(r.get("tts_names"), list):
        r["tts_names"] = [n for n in r["tts_names"] if not bad(n)]
    for f in ("order", "new_items", "items"):
        if isinstance(r.get(f), list):
            r[f] = clean_items(r[f])
    if isinstance(r.get("order_note"), str) and bad(r["order_note"]):
        r["order_note"] = None
    st = r.get("state")
    if isinstance(st, dict) and isinstance(st.get("order_note"), str) and bad(st["order_note"]):
        st = dict(st)
        st.pop("order_note")
        r["state"] = st
    return r
