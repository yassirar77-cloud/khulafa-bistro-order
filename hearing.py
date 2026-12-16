"""
Sound-alike matching between what the phone's speech-to-text wrote and the menu.

Speech-to-text often writes a menu word as another word that sounds the same:
"limau ais" comes out as "lima ais", "teh tarik" as "tertarik", "barli" as
"bali". This module finds phrases in a transcript that sound like a menu item,
so the AI is told about them (brain.py) and so a phrase that sounds like an
item is never silently kept as a cooking note.
"""
import re
from difflib import SequenceMatcher

from order_engine import MENU

NUMBER_WORDS = {
    "satu", "se", "dua", "tiga", "empat", "lima", "enam", "tujuh", "lapan", "sembilan", "sepuluh",
    "one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten",
}
# words a phrase may not start or end with ("lima" is allowed: it is the classic mishearing of "limau")
_EDGE = (NUMBER_WORDS - {"lima"}) | {
    "saya", "aku", "kami", "nak", "mahu", "mau", "bagi", "kasi", "minta", "order", "tambah", "lagi",
    "dengan", "dan", "sama", "and", "with", "pastu", "lepas", "tu", "itu", "ni", "ini", "ya", "je", "la",
    "lah", "tak", "kurang", "lebih", "please", "tolong", "boleh", "untuk", "yang", "ada", "kak", "bang",
    "boss", "bos", "dik", "eh", "ok", "okay", "tapi", "juga", "pun", "dulu", "sekali",
}
# words that mark a phrase as an instruction about an item, not an item itself
_INSTRUCTION = {
    "tak", "tidak", "jangan", "tanpa", "kurang", "lebih", "sikit", "sedikit", "banyak", "asing", "asingkan",
    "tambah", "extra", "no", "less", "more", "without", "letak", "atas", "tepi", "potong", "separuh",
    "bungkus", "tapau", "garing", "pedas", "manis", "tawar", "sejuk", "banjir", "nak", "je", "saja",
    "sahaja", "dulu", "lembik", "mentah", "straw", "gula", "untuk", "macam", "biasa", "campur", "kaw",
    "pekat", "cair", "hantar", "cepat", "semua", "satu", "dua", "tiga",
}
# an instruction word anywhere in a phrase means it is not a mis-heard item name
_NOT_IN_NAME = {"asing", "kurang", "lebih", "tak", "sikit", "banyak", "jangan", "tanpa", "nak"}
# English words customers mix in, as the menu spells them
_ENGLISH = {"ice": "ais", "iced": "ais", "tea": "teh", "coffee": "kopi", "hot": "panas", "lime": "limau",
            "water": "air", "egg": "telur", "chicken": "ayam", "rice": "nasi", "fried": "goreng",
            "mutton": "kambing", "beef": "daging", "fish": "ikan", "milk": "susu", "ginger": "halia"}
# what the speech-to-text is known to write for menu words (from the live logs)
_HEARD_AS = {
    "kuetiau": "kuey teow", "kuitiau": "kuey teow", "kwetiau": "kuey teow", "kuiter": "kuey teow",
    "kueytiau": "kuey teow", "koayteow": "kuey teow", "kuayteow": "kuey teow",
    "bahasa": "basah", "basa": "basah", "tertarik": "teh tarik", "tetarik": "teh tarik",
    "mihun": "bihun", "meehoon": "bihun", "mehun": "bihun", "megi": "maggi", "magi": "maggi", "maggie": "maggi",
    "meggi": "maggi", "indomie": "indomee", "indomi": "indomee", "nasik": "nasi", "beriani": "briyani",
    "biryani": "briyani", "biriyani": "briyani", "briani": "briyani", "martabak": "murtabak",
    "chapati": "capati", "tose": "tosai", "tosei": "tosai", "dosa": "tosai", "dose": "tosai",
    "nan": "naan", "non": "naan", "limo": "limau", "lemau": "limau", "bali": "barli", "barley": "barli",
    "copy": "kopi", "telor": "telur", "ayang": "ayam", "goring": "goreng", "going": "goreng",
    "canal": "canai", "chanai": "canai", "cenai": "canai", "horlick": "horlicks", "tomyum": "tomyam",
    "neskafe": "nescafe", "sirup": "sirap", "syrup": "sirap", "cis": "cheese", "chis": "cheese", "ciz": "cheese",
    "eyes": "ais", "ays": "ais",
}
_MILK_C = {"si", "see", "ci", "sea"}          # "teh si" = teh c (evaporated milk)
# said for an iced / a hot drink: with one of these the customer did ask for "ais" / "panas"
ICE_WORDS = {"ais", "ice", "iced", "eyes", "beng", "peng", "ping", "bing", "sejuk", "cold"}
HOT_WORDS = {"panas", "hot", "suam"}

# Whole phrases the phone's speech-to-text is known to write for something else (from the live record of
# real tables). They are put right in the sentence itself, before the AI and every check read it:
# (pattern, what was really said, the words that must not be menu words for the rule to apply)
_PHRASES = [
    (r"\bminggu\s+(?:ring|goreng|goring)\b", "maggi goreng", ("minggu",)),          # "minggu ring" = maggi goreng
    (r"\bnancy\s*'?s\b|\bnancis\b|\bnan\s+cis\b|\bnancy\b", "naan cheese", ("nancy", "nancis")),
    (r"\b(?:teho|theo|teo|deo)\s*(?:ais|ice|aiz|ays|iz|vic|wais|waiz)\b", "teh o ais", ("teho", "theo", "teo", "deo")),
    (r"\b(?:teho|theo|teo)\s*panasz?\b", "teh o panas", ("teho", "theo", "teo")),
    (r"\b(?:theo|teo)\b", "teh o", ("theo", "teo")),
    (r"\bpanasz\b", "panas", ("panasz",)),
    (r"\b(?:waiz|wais|aiz)\b", "ais", ("waiz", "wais", "aiz")),
    (r"(?<!kacang )\b(?:tanah|tanak)\b", "tak nak", ("tanah", "tanak")),              # "tanah sayur" = tak nak sayur
    (r"\bti\b", "teh", ("ti",)),                                                      # "ti" = tea
]
_MENU_WORDS = {w for name in MENU for w in re.findall(r"[a-z0-9/]+", name.lower())}
_FIXES = [(re.compile(p, re.IGNORECASE), to) for p, to, guard in _PHRASES if not (set(guard) & _MENU_WORDS)]


def fix(speech):
    """The sentence with the known mishearings put right ("minggu ring" -> "maggi goreng",
    "theopanas" -> "teh o panas", "tanah sayur" -> "tak nak sayur"). Everything else is untouched."""
    text = str(speech or "")
    for pattern, to in _FIXES:
        text = pattern.sub(to, text)
    return text
THRESHOLD = 0.85
ONE_WORD_THRESHOLD = 0.9


def sound(word):
    """A rough 'how it sounds' spelling, so teh/the, maggi/magi, kopi/copy compare equal."""
    w = _ENGLISH.get(word.lower(), word.lower())
    w = re.sub(r"[tkgd]h", lambda m: m.group()[0], w)
    w = w.replace("ph", "f")
    w = re.sub(r"ey|ee|ie|y", "i", w)
    w = re.sub(r"oo|ou", "u", w)
    w = re.sub(r"c(?!h)", "k", w)
    w = w.replace("q", "k")
    w = re.sub(r"(.)\1+", r"\1", w)
    if len(w) > 2 and w.endswith("h"):
        w = w[:-1]
    return w


def words(text):
    return re.findall(r"[a-z0-9/]+", str(text or "").lower().replace("-", " "))


def as_menu_words(tokens):
    """The same words as the menu would spell them, where the mishearing is a known one."""
    out = []
    for i, t in enumerate(tokens):
        if t in _MILK_C and i and tokens[i - 1] in ("teh", "kopi", "nescafe", "the", "tea", "copy"):
            out.append("c")
        else:
            out.extend(_HEARD_AS.get(t, _ENGLISH.get(t, t)).split())
    return out


def _sounds(tokens):
    return "".join(sound(t) for t in tokens)


_INDEX = [(name, _sounds(words(name)), len(words(name)), m.get("popularity") or 0) for name, m in MENU.items()]
_EXACT_SOUND = {}
for _n, _s, _w, _p in _INDEX:
    if _s not in _EXACT_SOUND or _p > _EXACT_SOUND[_s][1]:
        _EXACT_SOUND[_s] = (_n, _p)


# the same words in another order ("teh o ais limau" for "teh o limau ais")
_SAME_WORDS = {}
for _n in MENU:
    _w = tuple(sorted(_n.split()))
    if len(_w) >= 2:
        _SAME_WORDS.setdefault(_w, _n)


# the first three or more words of every menu name: "nasi goreng ayam" begins "nasi goreng ayam mamak"
_NAME_STARTS = {tuple(_n.split()[:_k]) for _n in MENU for _k in range(3, len(_n.split()) + 1)}


def _inside_a_longer_name(toks, i, j):
    """Are the words i..j the tail of a phrase that begins a menu name ("goreng ayam" in "nasi goreng ayam")?
    Then they are that dish being named, not a sound-alike of some other dish ("ayam goreng")."""
    return any(tuple(as_menu_words(toks[a:j])) in _NAME_STARTS for a in (i - 1, i - 2) if a >= 0)


# said first, these describe the drink before them ("teh c kosong ais"), they do not start a new item
_DESCRIBES_BEFORE = {"kosong", "kaw", "pekat", "cair", "besar", "kecil", "jumbo", "biasa", "special", "kurang", "lebih"}


def said_items(speech):
    """Menu items named word for word in the transcript (longest names first, known mishearings fixed)."""
    t = as_menu_words(words(speech))
    out, i = [], 0
    while i < len(t):
        for n in range(min(6, len(t) - i), 0, -1):
            name = " ".join(t[i:i + n])
            if name in MENU:
                out.append(name)
                i += n
                break
        else:
            i += 1
    return out


def _word_by_word(tokens, name):
    """With the same number of words, every word must itself sound like its partner."""
    for a, b in zip(tokens, words(name)):
        if SequenceMatcher(None, sound(a), sound(b), autojunk=False).ratio() < 0.6:
            return False
    return True


_DRINK_MARK = {"o", "c"}       # teh o / teh c / kopi o / kopi c: one letter, a different drink


def nearest(tokens, min_words=1):
    """Menu item that sounds most like these words: (name, score) or None."""
    s = _sounds(tokens)
    if len(s) < 5:
        return None
    hit = _EXACT_SOUND.get(s)
    if hit and len(words(hit[0])) >= min_words:
        return hit[0], 1.0
    best = None
    marks = {w for w in tokens if w in _DRINK_MARK}
    need = ONE_WORD_THRESHOLD if len(tokens) == 1 else THRESHOLD
    sm = SequenceMatcher(None, autojunk=False)
    sm.set_seq2(s)
    for name, ns, nw, pop in _INDEX:
        if nw < min_words or abs(len(ns) - len(s)) > 2:
            continue
        sm.set_seq1(ns)
        if sm.real_quick_ratio() < THRESHOLD or sm.quick_ratio() < THRESHOLD:
            continue
        r = sm.ratio()
        if r >= need and nw == len(tokens) and not _word_by_word(tokens, name):
            continue                       # same shape but one word is a different word ("basah" vs "ayam")
        if r >= need and marks != {w for w in words(name) if w in _DRINK_MARK}:
            continue                       # "kopi o panas" is not "kopi panas": the o / c is the drink itself
        if r >= need and (best is None or (r, pop) > (best[1], best[2])):
            best = (name, r, pop)
    return (best[0], best[1]) if best else None


def _all_menu_items(tokens):
    """Can these words be read as menu items said one after another, with nothing left over?"""
    ok = [True] + [False] * len(tokens)
    for end in range(1, len(tokens) + 1):
        ok[end] = any(ok[start] and " ".join(tokens[start:end]) in MENU for start in range(max(0, end - 5), end))
    return ok[-1]


def hints(speech, limit=4):
    """Phrases in the transcript that are not a menu item as written but sound like one.
    Returns [(heard, menu_name)], longest phrases first."""
    toks = words(speech)
    exact, found = [], []
    for n in range(min(5, len(toks)), 0, -1):
        for i in range(len(toks) - n + 1):
            g = toks[i:i + n]
            if " ".join(g) in MENU:
                exact.append((i, i + n))
                continue
            if g[0] in _EDGE or g[-1] in _EDGE or any(t in _NOT_IN_NAME for t in g) \
                    or all(t in NUMBER_WORDS for t in g):
                continue
            if _all_menu_items(g):
                continue                   # several menu items said word for word, one after another
            fixed = " ".join(as_menu_words(g))
            shuffled = None if g[0] in _DESCRIBES_BEFORE else _SAME_WORDS.get(tuple(sorted(fixed.split())))
            hit = (fixed, 1.0) if fixed in MENU else (shuffled, 1.0) if shuffled else nearest(as_menu_words(g))
            if hit and not _inside_a_longer_name(toks, i, i + n):
                found.append((i, i + n, " ".join(g), hit[0], hit[1]))
    out, taken = [], []
    for i, j, heard, name, score in sorted(found, key=lambda f: (-(f[1] - f[0]), -f[4])):
        inside = lambda a, b: a <= i and j <= b and (b - a) > (j - i)
        if any(inside(a, b) for a, b in exact + taken):
            continue                       # part of a longer phrase that already explains it
        if any(not (j <= a or b <= i) for a, b in taken):
            continue                       # overlaps a better hint
        if any(not (j <= a or b <= i) and not (i <= a and b <= j) for a, b in exact):
            continue                       # cuts across a menu item that was heard word for word
        taken.append((i, j))
        out.append((heard, name))
    return out[:limit]


def lima_reading(speech):
    """How "lima" in the transcript should be read: None (not said), "number" (5),
    "limau" (a mis-heard lime drink) or "both" (one of each, e.g. "lima lima ais")."""
    toks = words(speech)
    said = toks.count("lima")
    if not said:
        return None
    as_lime = sum(heard.split().count("lima") for heard, _ in hints(speech))
    if as_lime == 0:
        return "number"
    return "limau" if as_lime >= said else "both"


def item_like(note, own_item=None):
    """Menu item a 'note' really names, e.g. "lima ais" -> "limau ais". None for real instructions."""
    toks = words(note)
    if len(toks) < 2 or len(toks) > 5 or any(t in _INSTRUCTION for t in toks):
        return None
    fixed = " ".join(as_menu_words(toks))
    hit = (fixed, 1.0) if fixed in MENU and len(fixed.split()) >= 2 else nearest(as_menu_words(toks), min_words=2)
    if hit and hit[0] != (own_item or "").lower():
        return hit[0]
    return None
