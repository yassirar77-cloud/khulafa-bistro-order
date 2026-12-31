"""
Aisha's table manners.

The AI pipeline in main.py works out WHAT the customer wants.  This module
decides HOW Aisha answers, the way a trained waiter would:

  * short acknowledgement, repeat the item, then ONE follow-up
    (either a suggestion or "ada lagi?", never both)
  * at most two suggestions per order, none after the customer says no,
    never something already on the order
  * "ya" to an upgrade swaps the item, it does not add a second one
  * before closing: offer a drink once if there is none, read the order
    back, and only send it after the customer confirms

Everything she says is built from clips in static/audio/clips (cut from the
original voice recordings), so the text on screen and the voice always match.
"""
import io
import json
import re
import wave
from datetime import datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path

CLIP_DIR = Path(__file__).parent / "static" / "audio" / "clips"
MAX_SUGGESTIONS_PER_ORDER = 2

try:
    _M = json.loads((CLIP_DIR / "manifest.json").read_text(encoding="utf-8"))
except Exception as e:  # library missing -> Aisha stays text-only
    print(f"[Waiter] clip manifest not loaded: {e}")
    _M = {"clips": {}, "items": {}, "suggestions": []}

CLIPS = _M["clips"]
ITEM_CLIP = _M["items"]
SUGGESTIONS = _M["suggestions"]

YES = r"\b(ya|yup|yes|ok|okay|okey|boleh|nak|mau|mahu|betul|confirm|jom|can|try|tambah|upgrade|tukar|hantar|setuju)\b"
NO = r"\b(tak\s*payah|tak\s*nak|tak\s*mahu|tak\s*maju|x\s*maju|tak\s*apa|tak|x|tidak|takpe|taknak|takyah|no|skip|pass|jangan)\b"
WRONG = r"\b(tak\s*betul|x\s*betul|bukan\s*(tu|itu|ni|ini|macam\s*tu)?|salah|silap|wrong|not\s*right|eh)\b"
DONE = r"\b((?:i?tu)\s*(?:je|jer|jah|ja|jek)|itu\s*sahaja|itu\s*saja|tu\s*saja|cukup|sudah|dah|siap|habis|that\s*s\s*all|thats\s*all|tak\s*ada\s*(dah|lagi)?|takde\s*(dah|lagi)?|tiada\s*(dah|lagi)?)\b"
# "confirm", "hantar": the customer wants the order sent. Said to a suggestion ("nak upgrade?") it is not a yes to it.
SEND = r"\b(confirm(ed)?|hantar(kan)?|submit)(\s+(order|pesanan|oder))?(\s+ke\s+dapur)?\b"
# "nak tengok order", "apa ulang semula", "order saya apa": the customer wants to hear what is written down
SHOW_ORDER = (r"\b(tengok|lihat|semak|check|cek|baca|bacakan|ulang|ulangi|repeat|senarai|list)\w*\s+(balik\s+|semula\s+|"
              r"sekali\s+)?(order|pesanan|oder|odar)\b|\b(ulang|ulangi|repeat)\s*(semula|balik|lagi|sekali|please)\b|"
              r"\b(order|pesanan|oder)\s+(saya|aku|kami|kita)\s+(apa|mana|berapa)\b|\bapa\s+(yang\s+)?(saya|aku|kami|kita)"
              r"\s+(dah\s+|sudah\s+)?(order|pesan|oder)\b")


_BOUND = {}          # a branch's own copies of the menu modules (see branches.py); empty = the usual ones


def _mod(name):
    import importlib
    return _BOUND.get(name) or importlib.import_module(name)


def _menu():
    return _mod("order_engine").MENU


def _key(name):
    return (name or "").lower().strip()


def _is_drink(name):
    item = _menu().get(_key(name))
    return bool(item) and item.get("category") == "drink"


def has_drink(order):
    return any(_is_drink(i.get("name")) for i in order)


_FILLER = r"(la|lah|je|jer|ya|yea|ye|dik|kak|bang|boss|bos|tu|itu|ni|dah|saja|sahaja|please|pls|terima|kasih|thanks|thank|you|tq|k)"


def yes_no(speech):
    """'yes' / 'no' / 'done' / 'wrong' only when the customer said nothing else; anything more
    ("tak nak, bagi teh ais") goes to the AI so no words are lost."""
    s = re.sub(r"[^\w\s]", " ", _key(speech))
    words = s.split()
    if not words or len(words) > 5:
        return None
    after_done = re.sub(DONE, " ", re.sub(SEND, " ", s))
    if after_done != s and not re.sub(r"\b(" + _FILLER[1:-1] + r"|ok|okay|okey|ya|tak|x)\b", " ", after_done).strip():
        return "done"                    # "tu je", "cukup", "tak ada dah", "confirm", "hantar order"
    after_wrong = re.sub(WRONG, " ", s)
    if re.search(r"\b(tak|x|takde|tiada)\s*(ada\s*)?(yang\s*)?(salah|silap)\b", s):
        return None                      # "tak ada salah" means it is right: the AI reads it
    if after_wrong != s and re.search(r"\b(salah|silap|bukan|wrong|betul|right)\b", s) \
            and not re.sub(r"\b(" + _FILLER[1:-1] + r"|tak|x|no|order|pesanan|semua)\b", " ", after_wrong).strip():
        return "wrong"                   # "salah", "bukan tu", "eh salah la": something was written wrongly
    rest = re.sub(NO, " ", s)
    is_no = rest != s
    rest2 = re.sub(YES, " ", rest)
    is_yes = rest2 != rest
    if re.sub(r"\b" + _FILLER + r"\b", " ", rest2).strip():
        return None                      # there is more in the sentence than yes/no
    if is_no:
        return "no"
    return "yes" if is_yes else None


# ── speech building ─────────────────────────────────────────────────────

def say_url(clip_ids):
    ids = [c for c in clip_ids if c in CLIPS]
    return "/api/voice/say?c=" + ",".join(ids) if ids else None


def audio_matches(clip_ids):
    url = say_url(clip_ids)
    return [{"audio_path": url, "audio_exists": True}] if url else []


@lru_cache(maxsize=512)
def render(ids_csv):
    """Join clips into one WAV so Aisha speaks in one breath, not clip by clip."""
    ids = [c for c in ids_csv.split(",") if c in CLIPS]
    if not ids:
        return None
    out = io.BytesIO()
    params = None
    frames = []
    prev_kind = None
    for cid in ids:
        with wave.open(str(CLIP_DIR / f"{cid}.wav"), "rb") as w:
            if params is None:
                params = (w.getnchannels(), w.getsampwidth(), w.getframerate())
            kind = CLIPS[cid].get("kind")
            if prev_kind is not None:
                # item + its quantity run together; a new sentence gets a breath
                gap = 0.05 if kind == "number" else 0.11 if (kind == "item" and prev_kind in ("item", "number")) else 0.2
                frames.append(b"\x00" * (int(params[2] * gap) * params[0] * params[1]))
            frames.append(w.readframes(w.getnframes()))
            prev_kind = kind
    with wave.open(out, "wb") as w:
        w.setnchannels(params[0]); w.setsampwidth(params[1]); w.setframerate(params[2])
        w.writeframes(b"".join(frames))
    return out.getvalue()


def item_clips(name, qty=1):
    cid = ITEM_CLIP.get(_key(name))
    if not cid:
        return []
    out = [cid]
    if 1 < int(qty or 1) <= 10:
        out.append(f"num_{int(qty)}")
    return out


def _item_text(i):
    q = int(i.get("qty", 1) or 1)
    name = i.get("said") or i["name"]                 # the customer's own name for it ("Nasi Kandar Ayam")
    t = f"{name} {q}" if q > 1 else name
    mods = i.get("modifiers") or []
    return f"{t} ({', '.join(mods)})" if mods else t


def _txt(cid):
    return CLIPS.get(cid, {}).get("text", "")


def _pick(options, state, slot):
    """Rotate through wordings so she doesn't repeat the same line every turn."""
    n = state.get("turn", 0)
    opts = [o for o in options if o in CLIPS] or options
    return opts[(n + slot) % len(opts)]


def _more(state):
    return _pick(["more_1", "more_2", "more_4", "more_3"], state, 0)


def _ack(state):
    return _pick(["ack_catat", "ack_noted"], state, 0)


def _reply(result, clips, text, state, action=None, **extra):
    result = dict(result)
    result.pop("upsell", None)
    result.pop("upsell_audio", None)
    result["text"] = text
    result["audio_matches"] = audio_matches(clips)
    result["has_audio"] = bool(result["audio_matches"])
    if action:
        result["action"] = action
    state["turn"] = state.get("turn", 0) + 1
    result["state"] = state
    result["waiter"] = True
    result.update(extra)
    return result


def _base(order):
    return {"new_items": [], "extracted_items": [], "order": order,
            "total": round(sum(i["price"] * i["qty"] for i in order), 2), "pipeline": "waiter"}


# ── suggestions ─────────────────────────────────────────────────────────

def pick_suggestion(new_items, order, state):
    if len(new_items) != 1 or state.get("declined"):
        return None
    if state.get("n_sug", 0) >= MAX_SUGGESTIONS_PER_ORDER:
        return None
    key = _key(new_items[0]["name"])
    in_order = {_key(i["name"]) for i in order}
    offered = set(state.get("offered", []))
    menu = _menu()

    def ok(s):
        return s["offer"] in menu and s["offer"] not in in_order and s["offer"] not in offered and s["clip"] in CLIPS

    for s in SUGGESTIONS:                       # exact upgrade for this item
        if key in s["when"] and ok(s):
            return s
    if _is_drink(key) or has_drink(order):
        return None
    for s in SUGGESTIONS:                       # drink pairing for a food family
        fam = [w[1:] for w in s["when"] if w.startswith("@")]
        if any(key.startswith(f) for f in fam) and ok(s):
            return s
    return None


# ── replies ─────────────────────────────────────────────────────────────

def greeting():
    hour = datetime.now(timezone(timedelta(hours=8))).hour   # Malaysia time
    if 5 <= hour < 12:
        clips = ["greet_pagi"]
    elif 12 <= hour < 15:
        clips = ["greet_tengahari"]
    elif 15 <= hour < 19:
        clips = ["greet_petang", "ask_order"]
    else:
        clips = ["greet_malam", "ask_order"]
    text = " ".join(_txt(c) for c in clips) or "Selamat datang ke Khulafa Bistro! Nak order apa?"
    return {"text": text, "audio_matches": audio_matches(clips), "has_audio": bool(say_url(clips))}


def _readback(order, state):
    state["awaiting"] = "confirm"
    clips = ["readback"]
    for i in order:
        clips += item_clips(i["name"], i.get("qty", 1))
    clips.append("is_correct")
    text = "Saya ulang pesanan ya: " + ", ".join(_item_text(i) for i in order) + ". Betul ke pesanan ni?"
    if any(i.get("said") for i in order):
        # a plate with the customer's own name has no recording: the phone's voice reads the whole order
        return _reply(_base(order), [], text, state, action="readback", speak=text)
    return _reply(_base(order), clips, text, state, action="readback")


def _close(order, state):
    """Customer is done: offer a drink once, then read the order back."""
    if not order:
        return _reply(_base(order), ["ask_order"], _txt("ask_order"), state, action="none")
    if not has_drink(order) and not state.get("drink_asked"):
        state["drink_asked"] = True
        state["awaiting"] = "drink"
        return _reply(_base(order), ["add_drink"], _txt("add_drink"), state, action="ask_drink")
    return _readback(order, state)


FIX_TEXT = "Maaf ya. Yang mana satu salah? Sebut nama item tu, saya betulkan."
CHATTER_TEXT = "Baik. Kalau nak order, sebut je nama makanan atau minuman."
CONFIRM_HINT_TEXT = "Kalau pesanan dah betul, cakap \"betul\" atau tekan Confirm Order."
HARD_TO_HEAR_TEXT = "Maaf, saya susah nak dengar. Cuba dekatkan telefon dan sebut nama makanan satu-satu."
MISSED_TEXT = "Yang lain tu, boleh sebut sekali lagi?"
ONE_MORE_TEXT = "Kalau nak tambah, sebut \"satu lagi\"."
_JUST_ORDERING = {"saya", "aku", "kami", "nak", "mahu", "mau", "order", "oder", "pesan", "boleh", "tolong", "ya", "la",
                  "lah", "hello", "helo", "hai", "hi", "aisha", "makan", "minum", "please", "sikit", "kejap"}


def _kandar_question():
    """"Nasi kandar lauk apa? Ayam, ikan atau daging?" - with the plates this shop has."""
    menu, hearing = _menu(), _mod("brain").hearing
    have = [d for d in ("ayam", "ikan", "daging", "kambing", "sotong", "udang")
            if d in hearing.PLATE_DISHES and (f"nasi {d}" in menu or f"nasi putih {d}" in menu)]
    if not have:
        return None
    return "Nasi kandar lauk apa? " + (", ".join(have[:-1]).capitalize() + " atau " + have[-1] if len(have) > 1 else have[0].capitalize()) + "?"


def _only_wants_to_order(speech):
    said = set(re.findall(r"[a-z]+", str(speech or "").lower()))
    return bool(said & {"order", "oder", "pesan"}) and said <= _JUST_ORDERING


def _worth_saying(part):
    """Is a part of the sentence that could not be read worth telling the customer about? Two words or more,
    a long word, or a word of the menu ("ayam") may be a dish that was missed. A stray short sound ("van" in
    "van milo ais") is not: saying "tak dengar jelas" over it only makes a right order sound wrong."""
    hearing = _mod("brain").hearing
    said = hearing.words(part)
    return len(said) >= 2 or any(len(w) >= 5 or w in hearing.FOOD_WORDS for w in said)
ASK_NAME_TEXT = "Boleh sebut sekali lagi nama makanan atau minuman tu?"
MAX_SPOKEN_UNCLEAR = 2          # after this many in a row she stops talking over a noisy table


def _which_wrong(order, state):
    """The customer says the order is wrong but not what: ask, and keep everything as it is."""
    if not order:
        return _reply(_base(order), ["ask_order"], _txt("ask_order"), state, action="none")
    state["fixing"] = True                           # the next sentence names what to correct
    return _reply(_base(order), ["which_one"], FIX_TEXT, state, action="sync", fixing=True)


def _send(order, state):
    clips = ["sent_kitchen", "wait", "thanks"]
    text = " ".join(_txt(c) for c in clips)
    r = _reply(_base(order), clips, text, {}, action="confirm_order")
    r["state"] = {}                                  # next customer starts fresh
    return r


def before(speech, order, state, confirmed=False):
    """Handle answers to Aisha's own questions. Returns a reply, or None to
    let the AI pipeline understand the message."""
    order = list(order or [])
    if confirmed:                                   # tapped the Confirm button
        return _send(order, state) if order else _close(order, state)

    ans = yes_no(speech)
    if ans is None:
        return None                                 # more than yes/no: the AI reads the whole sentence
    offer = state.pop("offer", None)
    awaiting = state.pop("awaiting", None)
    state.pop("unclear_n", None)
    state.pop("fixing", None)

    if ans == "wrong":
        says_wrong = re.search(r"\b(salah|silap|wrong|betul|right)\b", _key(speech))
        if (offer or awaiting == "drink") and not says_wrong:
            ans = "no"                              # a bare "bukan" to a suggestion is just a no
        else:
            if offer:
                state["declined"] = True            # "salah" is about the order, and no more suggestions
            return _which_wrong(order, state)

    if ans == "done":                               # finished ordering
        if awaiting == "confirm":
            return _send(order, state)
        if offer:
            state["declined"] = True
        return _readback(order, state) if awaiting == "drink" else _close(order, state)

    if not offer and not awaiting:                  # a bare yes/no after "Ada lagi tak?"
        if ans == "no":
            return _close(order, state)
        c = _more(state) if order else "ask_order"
        return _reply(_base(order), [c], _txt(c), state, action="none")

    if offer:
        if ans == "yes":
            menu = _menu()
            okey, trig = offer["offer"], offer.get("trigger")
            new = {"name": okey.title(), "qty": offer.get("qty") or 1, "price": menu[okey]["price"], "modifiers": []}
            if offer.get("mode") == "swap":
                for idx, it in enumerate(order):
                    if _key(it["name"]) == trig:
                        new["qty"] = it.get("qty", 1)
                        new["modifiers"] = it.get("modifiers", [])
                        order[idx] = new
                        break
                else:
                    order.append(new)
            else:
                order.append(new)
            ack = _ack(state)
            more = _more(state)
            clips = [ack] + item_clips(new["name"], new["qty"]) + [more]
            text = f"{_txt(ack)} {_item_text(new)}. {_txt(more)}"
            r = _base(order)
            r["new_items"] = [new]
            return _reply(r, clips, text, state, action="add_items", upsell_accepted=True)
        if ans == "no" and offer.get("guess"):
            # "Maksud awak Air Suam?" - "bukan": she asks for the name once more, in plain words
            return _reply(_base(order), [], ASK_NAME_TEXT, state, action="none", speak=ASK_NAME_TEXT)
        if ans == "no":
            state["declined"] = True
            more = _more(state)
            return _reply(_base(order), ["takpe", more], f"{_txt('takpe')} {_txt(more)}", state, action="upsell_declined")
        return None                                 # they moved on; so do we

    if awaiting == "drink":
        if ans == "no":
            return _readback(order, state)
        if ans == "yes":
            state["awaiting"] = "drink"
            return _reply(_base(order), ["ask_drink"], _txt("ask_drink"), state, action="ask_drink")
        return None

    if awaiting == "confirm":
        if ans == "yes":
            return _send(order, state)
        if ans == "no":
            return _which_wrong(order, state)
        return None
    return None


def after(result, speech, state):
    """Re-voice the AI pipeline's result as a waiter would say it."""
    if not isinstance(result, dict) or result.get("status") == "reask":
        return result
    state.pop("offer", None)                        # an unanswered question is dropped: they moved on
    state.pop("awaiting", None)
    action = result.get("action")
    order = result.get("order") or []
    new_items = result.get("new_items") or []
    s = _key(speech)

    if action == "add_items" and new_items:
        ack = _ack(state)
        clips = [ack]
        for i in new_items:
            clips += item_clips(i["name"], i.get("qty", 1))
        text = f"{_txt(ack)} " + ", ".join(_item_text(i) for i in new_items) + "."
        sug = pick_suggestion(new_items, order, state)
        if sug:
            state["offer"] = {"offer": sug["offer"], "mode": sug["mode"], "trigger": _key(new_items[0]["name"])}
            state["n_sug"] = state.get("n_sug", 0) + 1
            state["offered"] = state.get("offered", []) + [sug["offer"]]
            clips.append(sug["clip"])
            text += " " + _txt(sug["clip"])
        else:
            more = _more(state)
            clips.append(more)
            text += " " + _txt(more)
        return _reply(result, clips, text, state)

    if action in ("confirm_order", "confirm"):
        return _close(order, state)

    if action in ("cancel_item", "cancel_by_index"):
        more = _more(state)
        tail = [more] if order else ["ask_order"]
        clips = ["cancel_that"] + tail
        return _reply(result, clips, " ".join(_txt(c) for c in clips), state)

    if action == "cancel_all":
        clips = ["removed", "ask_order"]
        r = _reply(result, clips, " ".join(_txt(c) for c in clips), {})
        r["state"] = {}
        return r

    if action == "change_item":
        add = result.get("add_item") or {}
        more = _more(state)
        clips = ["changed"] + item_clips(add.get("name"), add.get("qty", 1)) + [more]
        text = _txt("changed") + (f" {_item_text(add)}." if add.get("name") else "") + " " + _txt(more)
        return _reply(result, clips, text, state)

    if action == "cancel_request":
        if not order:
            return _reply(result, ["ask_order"], _txt("ask_order"), state)
        return _reply(result, ["which_one"], _txt("which_one"), state)

    if action == "disambiguate":
        result = dict(result)
        result["audio_matches"] = audio_matches(["which_one"])
        result["has_audio"] = bool(result["audio_matches"])
        result["state"] = state
        return result

    if action == "unclear":
        c = _pick(["unclear_2", "unclear_3"], state, 0)      # never "saya tak berapa faham" (the owner, 20 Dec)
        return _reply(result, [c], _txt(c), state)

    # free conversation: use a recorded line where one fits, else text only
    if re.search(r"\b(sedap|recommend|cadang|best|popular|laris|special)\b", s):
        return _reply(result, ["recommend"], _txt("recommend"), state)
    if re.search(r"\b(terima\s*kasih|thank|thanks|tq)\b", s):
        return _reply(result, ["thanks"], _txt("thanks"), state)
    if re.search(r"\b(hi|hello|helo|hey|assalamualaikum|salam|selamat)\b", s):
        c = "ask_order" if not order else _more(state)
        return _reply(result, [c], _txt(c), state)
    result = dict(result)
    result["audio_matches"] = []        # never play the old mis-cut recordings
    result["has_audio"] = False
    result.pop("upsell", None)
    result.pop("upsell_audio", None)
    state["turn"] = state.get("turn", 0) + 1
    result["state"] = state
    return result


# ── replies built from the AI's understanding (brain.py) ────────────────

def asked(state):
    """What Aisha last asked, in words the AI can use as context."""
    if state.get("offer"):
        sug = next((x for x in SUGGESTIONS if x["offer"] == state["offer"]["offer"]), None)
        return "Suggested an item: " + (_txt(sug["clip"]) if sug else state["offer"]["offer"])
    if state.get("awaiting") == "drink":
        return "Nak tambah minuman? / Nak minum apa?"
    if state.get("awaiting") == "confirm":
        return "Read the whole order back and asked: Betul ke pesanan ni?"
    if state.get("awaiting") == "kandar":
        return "The customer ordered nasi kandar. Asked: nasi kandar lauk apa? (they now name the dish: ayam, ikan, daging ...)"
    if state.get("awaiting") == "lauk":
        return state.get("lauk")
    if state.get("fixing"):
        return "The customer said the order is wrong. Asked: which item is wrong? (they now name what to correct)"
    return None


# a longer sentence still counts as "yes" to a suggestion only when it is made of words like these
_YES_FIRST = {"ya", "yes", "yup", "yeah", "haah", "aah", "ok", "okay", "okey", "boleh", "jom", "sure", "can", "betul", "set"}
_YES_WORDS = _YES_FIRST | {
    "ye", "yea", "ha", "ah", "bole", "nak", "mahu", "mau", "jadi", "on", "bagi", "kasi", "beri", "tambah", "upgrade",
    "tukar", "ambil", "try", "cuba", "satu", "lah", "la", "je", "jer", "tu", "itu", "ni", "yang", "juga", "pun",
    "please", "pls", "terima", "kasih", "thanks", "thank", "you", "tq", "baik", "bagus", "good", "sedap", "best",
    "lagi", "saya", "aku", "kami", "kita", "dik", "kak", "bang", "boss", "bos", "besar", "jumbo", "sekali", "k",
    "kalau", "macam", "gitu", "dengan", "sama", "dan", "puas",
}


# said to agree that the order read back is right, or to send it
_CONFIRMS = _YES_FIRST | {
    "confirm", "hantar", "setuju", "correct", "right", "dah", "sudah", "siap", "cukup", "done", "teruskan",
    "submit", "proceed", "tepat", "benar", "bagus", "baik", "ye", "yea", "tq", "thanks", "terima",
}


def confirms(speech):
    """Did the customer really agree that the order is right? An order goes to the kitchen only on a word
    that says so ("betul", "ya", "ok", "hantar", "dah", "tu je") - never on noise the AI read a yes into."""
    words = re.findall(r"[a-z0-9]+", str(speech or "").lower().replace("'", ""))
    return not words or any(w in _CONFIRMS or w.startswith(("betul", "confirm", "hantar", "setuju", "ok")) for w in words)


def says_yes(speech, offer):
    """Is this sentence really a yes to the suggestion? "boleh juga, bagi yang jumbo" is; "saya mahu order
    boleh" is not - a suggestion changes the bill, so it is only taken on a clear yes."""
    words = re.findall(r"[a-z0-9]+", str(speech or "").lower())
    if not words:
        return True                                 # nothing to judge by: the AI's reading stands
    if offer.get("mode") == "swap" and not offer.get("guess") and keeps_the_first(words, offer):
        return False
    start = [w for w in words if w not in ("saya", "aku", "kami", "ha", "eh", "em", "hmm")]
    if start and start[0] in _YES_FIRST:
        return True
    about = set(str(offer.get("offer") or "").split()) | set(str(offer.get("trigger") or "").split())
    if set(words) & {"lagi", "tambah"} and not set(words) & (about - {"ais", "panas"}) and not set(words) & _YES_FIRST:
        return False                                # "satu lagi": one more of what they have, not the suggestion
    return all(w in _YES_WORDS or w in about for w in words)


def keeps_the_first(words, offer):
    """"Nak teh ais satu" (Bistro T74, 25 Dec) after "teh ais jumbo lagi puas, nak upgrade?" was written as the
    jumbo, and "satu" alone (T27) too; both customers had to take it off again. Naming the drink they already have,
    or only how many, is no yes to a dearer one."""
    brain = _mod("brain")
    trig, new = str(offer.get("trigger") or "").split(), set(str(offer.get("offer") or "").split())
    said = brain.hearing.as_menu_words(words)
    if set(said) & ((new - set(trig)) | {"upgrade", "tukar", "besar", "ya", "ye", "yes", "ok", "okay", "okey", "boleh", "jom"}):
        return False
    number = lambda w: w.isdigit() or w in brain._NUM
    return all(number(w) for w in said) or (bool(trig) and any(said[i:i + len(trig)] == trig for i in range(len(said))))


def _accept_offer(order, offer):
    menu = _menu()
    okey, trig = offer["offer"], offer.get("trigger")
    new = {"name": okey.title(), "qty": offer.get("qty") or 1, "price": menu[okey]["price"], "modifiers": []}
    order = list(order)
    if offer.get("mode") == "swap":
        for idx, it in enumerate(order):
            if _key(it["name"]) == trig:
                new["qty"] = it.get("qty", 1)
                new["modifiers"] = it.get("modifiers", [])
                order[idx] = new
                return order, new
    order.append(new)
    return order, new


def _did_you_mean(base, speech, state, unmatched=(), done=lambda r: r):
    """Nothing could be written, but the words sound like dishes on the menu: Aisha asks "Maksud awak Air Suam?"
    (or "... atau Teh Tarik?") instead of "tak faham". A yes adds the first one; any name said is read as usual.
    Returns None when nothing on the menu sounds like what was said."""
    hearing = _mod("brain").hearing
    text = hearing.fix(" ".join(unmatched) if unmatched else speech)
    if set(hearing.words(text)) & hearing.OFF_MENU_FOODS:
        return None                                   # "burger", "nasi kerabu": a real food we do not sell
    if not unmatched and re.search(r"\b(tak\s*nak|taknak|tak\s*mahu|tak\s*payah|jangan\w*)\b", text):
        menu_words = {w for k in _mod("brain").MENU for w in k.split() if len(w) >= 4}
        if not set(hearing.words(text)) & menu_words:
            return None                               # "tak nak pantang tak nak" (Bistro T46): a refusal, not a dish
    # "tak nak gula" (Bistro T14, 25 Dec) was asked back as "Tosai Gula?": what they do not want is not a dish
    text = re.sub(r"\b(?:tak\s*nak|taknak|tak\s*mahu|jangan|kurang)\s+\w+", " ", text)
    near = hearing.closest(text)
    if not near:
        return None
    names = [n for n, _ in near]
    qty = _mod("brain")._number(hearing.words(hearing.fix(speech))) or 1
    state["offer"] = {"offer": names[0], "mode": "add", "qty": qty, "guess": True}
    shown = " atau ".join(n.title() for n in names)
    lead = ("Maaf, " + ", ".join(unmatched) + " tak ada dalam menu kami. ") if unmatched else ""
    ask = f"{lead}Maksud awak {shown}?"
    print(f"[Waiter] nothing written for '{speech}': asking about {names}")
    return done(_reply(base, [], ask, state, action="sync", speak=ask))


def respond(understood, order, state, speech):
    """Turn what the AI understood into the new order + Aisha's reply."""
    brain = _mod("brain")
    order = list(order or [])
    offer = state.pop("offer", None)
    awaiting = state.pop("awaiting", None)
    unclear_n = state.pop("unclear_n", 0)
    fixing = state.pop("fixing", None)
    ans = understood.get("answer_to_aisha")
    intent = understood.get("intent")
    speech = understood.get("_read_as") or speech     # the sentence as it was read ("tewas" -> "teh o ais")
    moved_on = False
    changes = []

    def still_asking():
        """Nothing was understood: whatever Aisha asked is still waiting for its answer."""
        if offer:
            state["offer"] = offer
        if awaiting:
            state["awaiting"] = awaiting
        if fixing:
            state["fixing"] = True

    if offer and ans == "yes" and not says_yes(speech, offer) \
            and not any(yes_no(a) == "yes" for a in understood.get("_alts") or []):
        # the AI read a yes into a sentence that was about something else: nothing is added to the bill.
        # (A plain "okey" in another reading of the same sentence does count: the phone wrote "Kan" for it.)
        print(f"[Waiter] '{speech}' is not a clear yes to the suggestion '{offer.get('offer')}': not added")
        ans, offer = None, None
        if not understood.get("ops") and intent in ("order", "unclear", "other", None):
            moved_on = True                           # said to Aisha, just not a yes: she moves on, out loud
    if awaiting == "confirm" and ans == "yes" and not confirms(speech):
        # the AI read a yes into a sentence with no word of agreement (noise while she waited for
        # "betul"): the order is NOT sent; her question is still waiting
        print(f"[Waiter] '{speech}' has no word that confirms the order: not sent")
        ans = None
        if not understood.get("ops") and intent in ("order", "done", "other", None):
            intent = "unclear"
    named = [o for o in understood.get("ops") or [] if offer and o.get("op") == "add" and _key(o.get("item")) == offer.get("offer")]
    if offer and ans == "yes" and named and offer.get("mode") != "swap":
        # "okey telur mata satu ..." after "Maksud awak Telur Mata?" (Signature T69, 30 Dec) was written twice:
        # the dish they named is the yes, with the number and the requests they said
        print(f"[Waiter] '{offer.get('offer')}' was named with the yes: written once")
    elif offer and ans == "yes":
        order, new = _accept_offer(order, offer)
        changes.append({"kind": "added", "line": new})
    elif offer and ans == "no":
        state["declined"] = True

    # the same thing said again straight after her answer is not ordered a second time
    last_said, state["last_said"] = state.get("last_said"), speech
    ops, said_again = understood.get("ops"), []
    if last_said and not (awaiting or fixing):
        ops, said_again = brain.said_again(ops, speech, last_said, order)
        if said_again:                               # still going through the same order, one dish at a time
            state["last_said"] = " ".join((last_said + " " + speech).split()[-40:])
    order, ch, unmatched = brain.apply(ops, order)
    changes += ch
    unmatched += [u for u in understood.get("unmatched", []) if u not in unmatched]
    if intent not in ("order", "unclear", None):
        unmatched = [u for u in unmatched if len(u.split()) <= 3 and intent == "question"]

    note = understood.get("order_note")
    if note:
        notes = [n for n in state.get("order_notes", [])]
        for n in brain.clean_notes([note]):
            if n not in notes:
                notes.append(n)
        state["order_notes"] = notes[:5]
        changes.append({"kind": "order_note", "note": note})

    def done(r):
        r["order_note"] = "; ".join(state.get("order_notes", [])) or None
        if r.get("action") == "confirm_order":
            r["state"] = {}
        return r

    base = _base(order)
    base["pipeline"] = "brain:" + str(understood.get("_by", ""))
    ask_kandar = understood.get("_ask") == "kandar" and _kandar_question()
    ask_text = understood.get("_ask_text")            # "Kambing ada Kambing Mysur dan Kambing Perut. Nak yang mana?"
    state.pop("lauk", None)
    if understood.get("_ask") == "lauk":
        state["awaiting"], state["lauk"] = "lauk", understood.get("_ask_ctx")
    if ask_text and not changes:
        return done(_reply(base, [], ask_text, state, action="sync", speak=ask_text))
    if ask_kandar and not changes:
        state["awaiting"] = "kandar"
        return done(_reply(base, [], ask_kandar, state, action="sync", speak=ask_kandar))

    # answers to Aisha's own questions, when the customer changed nothing else
    if not changes:
        if awaiting == "confirm" and ans == "yes":
            keep = "; ".join(state.get("order_notes", [])) or None
            r = _send(order, state)
            r["order_note"] = keep
            return r
        if awaiting == "confirm" and ans == "no":
            return done(_which_wrong(order, state))
        if awaiting == "drink" and ans == "no":
            return done(_readback(order, state))
        if awaiting == "drink" and ans == "yes":
            state["awaiting"] = "drink"
            return done(_reply(base, ["ask_drink"], _txt("ask_drink"), state, action="ask_drink"))
        if intent not in ("order", "change") and re.search(SHOW_ORDER, _key(speech)):
            # never "maaf, saya tak pasti" or silence (Sek 6 T51, Bistro T60, 21 Dec): she reads the order back
            if not order:
                return done(_reply(base, ["ask_order"], "Belum ada pesanan lagi. " + _txt("ask_order"), state,
                                   action="sync"))
            return done(_readback(order, state))
        if moved_on:
            # they answered her suggestion with something that was not a yes: the suggestion is dropped and she
            # asks what else they want - in her own voice, so the customer is not left with silence
            more = _more(state) if order else "ask_order"
            return done(_reply(base, [more], _txt(more), state, action="sync"))
        if order and awaiting != "confirm" and intent in ("other", "unclear", "done", None) \
                and re.search(SEND, _key(speech)) and not re.search(r"\b(jangan|belum|tak|nanti|x)\b", _key(speech)):
            # "water confirm confirm": they want the order sent. It is read back first, as always.
            if offer:
                state["declined"] = True
            return done(_close(order, state))
        if offer and ans == "no":
            more = _more(state)
            return done(_reply(base, ["takpe", more], f"{_txt('takpe')} {_txt(more)}", state, action="sync"))
        if intent == "done":
            return done(_close(order, state))
        if unmatched:
            asked_back = _did_you_mean(base, speech, state, unmatched, done)
            if asked_back:
                return asked_back
            more = _more(state) if order else "ask_order"
            sorry = "Maaf, " + ", ".join(unmatched) + " tak ada dalam menu kami."
            return done(_reply(base, [more], sorry + " " + _txt(more), state, action="sync", speak=sorry))
        if intent == "question" and understood.get("answer"):
            ans_text = str(understood["answer"])[:240]
            return done(_reply(base, [], ans_text, state, action="sync", speak=ans_text))
        if intent == "recommend":
            return done(_reply(base, ["recommend"], _txt("recommend"), state, action="sync"))
        if intent == "thanks":
            return done(_reply(base, ["thanks"], _txt("thanks"), state, action="sync"))
        if intent == "greeting":
            c = "ask_order" if not order else _more(state)
            return done(_reply(base, [c], _txt(c), state, action="sync"))
        still_asking()
        again = said_again or ([] if (offer or awaiting or fixing) else brain.already_ordered(speech, order))
        if again:
            # the customer said dishes that are already written down: tell them so, instead of "boleh ulang?"
            # or silence - a sentence that names their own dish is not noise
            more = _more(state)
            told = "Dah ada dalam pesanan: " + ", ".join(again) + "." + (" " + ONE_MORE_TEXT if said_again else "")
            return done(_reply(base, [more], told + " " + _txt(more), state, action="sync",
                               **({"speak": told} if said_again else {})))
        if awaiting == "confirm" and brain.already_ordered(speech, order):
            # "bru coffee satu" after "betul ke pesanan ni?" (Bistro T26, 25 Dec): it is there; she still waits for "betul"
            return done(_reply(base, [], CONFIRM_HINT_TEXT, state, action="sync", speak=CONFIRM_HINT_TEXT))
        if intent in ("order", None) and not (offer or awaiting or fixing) and _only_wants_to_order(speech):
            # "saya nak order": she asks what they would like, not "boleh ulang?"
            c = "ask_order" if not order else _more(state)
            return done(_reply(base, [c], _txt(c), state, action="sync"))
        if intent == "other":
            # people talking to each other, or noise: nothing is written and Aisha does not interrupt
            hint = CONFIRM_HINT_TEXT if awaiting == "confirm" else CHATTER_TEXT
            return done(_reply(base, [], hint, state, action="sync", quiet=True, noise=True))
        if not (offer or awaiting or fixing) and not brain.hearing.for_aisha(speech):
            # nothing in it is a food, a number or an ordering word, and Aisha had asked nothing:
            # noise or talk at the table. She does not ask "boleh ulang?" over it.
            print(f"[Noise] '{speech}' has nothing about an order: Aisha stays quiet")
            return done(_reply(base, [], CHATTER_TEXT, state, action="sync", quiet=True, noise=True))
        if not (offer or awaiting or fixing):
            asked_back = _did_you_mean(base, speech, state, (), done)
            if asked_back:
                return asked_back
        state["unclear_n"] = unclear_n + 1
        if unclear_n >= MAX_SPOKEN_UNCLEAR:
            return done(_reply(base, [], HARD_TO_HEAR_TEXT, state, action="sync", quiet=True, noise=True))
        c = ["unclear_2", "unclear_3"][unclear_n % 2]      # never "saya tak berapa faham" (the owner, 20 Dec)
        return done(_reply(base, [c], _txt(c), state, action="sync"))

    # something changed: say exactly what was written down
    added = [c["line"] for c in changes if c["kind"] == "added"]
    parts, clips = [], []
    only_notes = all(c["kind"] in ("noted", "order_note") for c in changes)
    if any(c["kind"] == "cleared" for c in changes) and not order:
        clips = ["removed", "ask_order"]
        r = _reply(base, clips, " ".join(_txt(c) for c in clips), state, action="sync")
        r["state"] = {}
        r["order_note"] = None
        return r
    if only_notes and "can_do" in CLIPS:
        clips.append("can_do")
        parts.append(_txt("can_do"))
    elif any(c["kind"] == "removed" for c in changes) and not added:
        clips.append("cancel_that")
        parts.append(_txt("cancel_that"))
    elif any(c["kind"] == "replaced" for c in changes) and not added:
        clips.append("changed")
        parts.append(_txt("changed"))
    else:
        ack = _ack(state)
        clips.append(ack)
        parts.append(_txt(ack))
    for c in changes:
        k = c["kind"]
        if k == "added":
            now = next((l.get("qty", 1) for l in order if l["name"] == c["line"]["name"]
                        and list(l.get("modifiers") or []) == list(c["line"].get("modifiers") or [])), 0)
            if now > c["line"].get("qty", 1):
                # the dish was already on the order: say what the order now holds, so a dish said twice
                # (a customer repeating themself) is heard as "dua" at once and not only at the read-back
                clips += item_clips(c["line"]["name"], now)
                parts.append(f"{_item_text(c['line'])}, jadi {now}.")
            else:
                clips += item_clips(c["line"]["name"], c["line"].get("qty", 1))
                parts.append(_item_text(c["line"]) + ".")
        elif k == "noted":
            parts.append(f"{c['line']['name']}: {', '.join(c['line']['modifiers'])}.")
        elif k == "qty":
            clips += item_clips(c["line"]["name"], c["line"].get("qty", 1))
            parts.append(_item_text(c["line"]) + ".")
        elif k == "replaced":
            clips += item_clips(c["line"]["name"], c["line"].get("qty", 1))
            parts.append(f"{c['old']['name']} → {_item_text(c['line'])}.")
        elif k == "removed" and added:
            parts.append(f"Buang {c['line']['name']}.")
        elif k == "order_note":
            parts.append(f"Nota: {c['note']}.")
    if said_again:
        parts.append("Dah ada dalam pesanan: " + ", ".join(said_again) + ". " + ONE_MORE_TEXT)
    if unmatched:
        parts.append("Maaf, " + ", ".join(unmatched) + " tak ada dalam menu kami.")
    missed = any(_worth_saying(u) for u in understood.get("noise") or []) and not unmatched
    if missed:
        # something else was said that could not be read ("nasi goreng ayam the voi"): the customer is told,
        # so a dish that was not caught is said again now and not discovered missing at the table
        parts.append(MISSED_TEXT)

    if intent == "done" and order:
        # they ordered and finished in one breath: go straight to closing
        closing = _close(order, state)
        closing["text"] = " ".join(parts) + " " + closing["text"]
        url = closing["audio_matches"][0]["audio_path"].split("c=")[1].split(",") if closing["audio_matches"] else []
        closing["audio_matches"] = audio_matches(clips + url)
        closing["new_items"] = added
        return done(closing)

    own_names = any(l.get("said") for l in added)
    if ask_text:
        r = _reply(base, clips, " ".join(parts + [ask_text]), state, action="sync", speak=ask_text)
        return done(r)
    if ask_kandar:
        state["awaiting"] = "kandar"
        r = _reply(base, clips, " ".join(parts + [ask_kandar]), state, action="sync", speak=ask_kandar)
        r["new_items"] = added
        return done(r)
    sug = pick_suggestion(added, order, state) if len(changes) == 1 and added and not missed and not own_names else None
    if sug:
        state["offer"] = {"offer": sug["offer"], "mode": sug["mode"], "trigger": _key(added[0]["name"])}
        state["n_sug"] = state.get("n_sug", 0) + 1
        state["offered"] = state.get("offered", []) + [sug["offer"]]
        clips.append(sug["clip"])
        parts.append(_txt(sug["clip"]))
    else:
        more = _more(state) if order else "ask_order"
        clips.append(more)
        parts.append(_txt(more))
    if own_names:
        # "Nasi Kandar Ayam" has no recording: the phone's voice says what was written, then her "ada lagi?"
        r = _reply(base, clips[-1:], " ".join(parts), state, action="sync", speak=" ".join(parts[:-1]))
        r["new_items"] = added
        return done(r)
    r = _reply(base, clips, " ".join(parts), state, action="sync")
    r["new_items"] = added
    if unmatched:                                   # no recording for this: the phone's own voice says it
        r["speak"] = "Maaf, " + ", ".join(unmatched) + " tak ada dalam menu kami."
    elif missed:
        r["speak"] = MISSED_TEXT
    return done(r)
