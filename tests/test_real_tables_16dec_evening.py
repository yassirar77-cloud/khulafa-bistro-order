"""What real tables said on the evening of 16 Dec 2026, after the noise update went live, replayed with the
AI's own answers from Aisha's record. iPhones wrote "teh o ais" as "tewas", "the voice", "chawais" and Aisha
stayed silent; "kampung" became "kambing"; a spoken "confirm" was taken as a yes to an upgrade."""
import copy
import json

import pytest

import branches

SHOPS = ["bistro", "vista", "sek6", "jakel", "signature"]


def ai(answer):
    class Msg:
        content = json.dumps(answer)

    class Fake:
        said_to_ai = []

        def with_options(self, **kw):
            return self

        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    Fake.said_to_ai.append(kw["messages"][1]["content"])
                    return type("R", (), {"choices": [type("C", (), {"message": Msg})]})
    return Fake()


def turn(branch, speech, answer, order=(), state=None, alts=()):
    """One sentence through Aisha, with the AI giving this answer. Returns (reply, what the AI was shown)."""
    state = {} if state is None else state
    eng = branches.engine(branch)
    client = ai(dict({"ops": [], "answer_to_aisha": None, "intent": "order", "order_note": None,
                      "unmatched": [], "answer": None}, **answer))
    out = eng.brain.understand(speech, [{"text": a, "confidence": 0.1} for a in alts], list(order),
                               eng.waiter.asked(state), [("test", client, "m")])
    return eng.waiter.respond(out, list(order), state, speech), client.said_to_ai[-1]


def line(branch, name, qty=1, mods=()):
    menu = branches.engine(branch).order_engine.MENU
    return {"name": name.title(), "qty": qty, "price": menu[name]["price"], "modifiers": list(mods)}


def got(r):
    return [(i["name"].lower(), i["qty"], i["modifiers"]) for i in r["order"]]


def add(*names):
    return {"ops": [{"op": "add", "item": n, "qty": 1, "notes": []} for n in names]}


# ── "teh o ais" as the phones wrote it ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,really", [
    ("tewas", "teh o ais"), ("the voice", "teh o ais"), ("the voi", "teh o ais"), ("chawais", "teh o ais"),
    ("cheoice", "teh o ais"), ("t uis", "teh o ais"), ("t u ais", "teh o ais"), ("tehovic", "teh o ais"),
    ("teori satu", "teh o ais satu"), ("tewi 1", "teh o ais 1"), ("the voice 1", "teh o ais 1"),
    ("order to aic", "order teh o ais"), ("tioic tak nak biji", "teh o ais tak nak biji"),
    ("teoves nasi goreng ayam", "teh o ais nasi goreng ayam"), ("nasi goreng ayam the voi", "nasi goreng ayam teh o ais"),
    ("signature ais limau", "saya nak teh o ais limau"), ("sanak teo ais limau", "saya nak teh o ais limau"),
    ("nasi goreng ayam teo limoiz", "nasi goreng ayam teh o limau ais"),
    ("teo panas tamoteo limo ais", "teh o panas tak mahu teh o limau ais"),
    ("teh tarik orang manis", "teh tarik kurang manis"),
    ("90 voice limau dengan teho sel5 tak nak busy", "nak teh o ais limau dengan teho sel5 tak nak biji"),
])
def test_what_the_phone_wrote_is_read_as_what_was_said(shop, heard, really):
    assert branches.engine(shop).brain.hearing.fix(heard) == really


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", [
    "semalam harimau malaya tewas", "tewas teruk malam tadi", "the voice of the people", "teh ais", "the ice",
    "Satu teh ais", "teh ais satu", "teh o ais", "Satu teh O ais", "teh c ais", "tiga teh ais", "tak ais", "tu ais",
    "roti tisu", "cheese naan", "orang ramai hari ni", "busy sangat hari ni", "limau ais", "this one", "tauhu",
])
def test_ordinary_sentences_are_left_as_they_were_said(shop, speech):
    assert branches.engine(shop).brain.hearing.fix(speech) == speech


@pytest.mark.parametrize("shop", SHOPS)
def test_no_menu_name_is_changed_by_the_hearing_rules(shop):
    h = branches.engine(shop).brain.hearing
    assert [n for n in h.MENU if h.fix(n) != n] == []


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard", ["tewas", "chawais", "the voice", "cheoice"])
def test_teh_o_ais_said_alone_is_written_not_met_with_silence(shop, heard):
    """Sek 7 T12 said it six times; each time Aisha stayed quiet because the phone wrote a word like "tewas"."""
    r, shown = turn(shop, heard, add("teh o ais"))
    assert 'CUSTOMER SAID: "teh o ais"' in shown
    assert got(r) == [("teh o ais", 1, [])] and r["has_audio"] and not r.get("quiet") and not r.get("noise")


def test_the_drink_after_the_dish_is_not_dropped_as_noise():
    """Sek 7 T07: "nasi goreng ayam the voi" - the rice was written, the teh o ais was thrown away as noise."""
    r, shown = turn("jakel", "nasi goreng ayam the voi", add("nasi goreng ayam mamak", "teh o ais"))
    assert "nasi goreng ayam teh o ais" in shown
    assert got(r) == [("nasi goreng ayam mamak", 1, []), ("teh o ais", 1, [])]


def test_talk_about_football_does_not_order_a_drink():
    r, shown = turn("jakel", "semalam harimau malaya tewas", {"intent": "other"})
    assert "tewas" in shown and r["order"] == [] and r.get("quiet")


# ── a word the menu itself has is not a mis-heard other word ──

def test_kampung_is_not_written_as_kambing():
    """Bistro T01: "kuetiau goreng kampung" was written as Kuey Teow Goreng Kambing (RM15)."""
    eng = branches.engine("bistro")
    hints = eng.brain.hearing.hints("saya nak maggi sup dengan kuetiau goreng kampung")
    assert not any("kambing" in name for _, name in hints)
    r, _ = turn("bistro", "saya nak maggi sup dengan kuetiau goreng kampung", add("maggi sup", "kuey teow goreng kambing"))
    assert got(r) == [("maggi sup", 1, []), ("kuey teow goreng", 1, ["kampung"])]
    assert "kambing" not in r["text"].lower()


def test_kambing_said_is_still_kambing():
    r, _ = turn("bistro", "kuetiau goreng kambing satu", add("kuey teow goreng kambing"))
    assert got(r) == [("kuey teow goreng kambing", 1, [])]


# ── one menu word is never "not on the menu" ──

@pytest.mark.parametrize("shop", SHOPS)
def test_maggi_sup_ayam_keeps_the_ayam_as_a_request(shop):
    """Vista T33: "maggi sup ayam" got Maggi Sup and "Maaf, ayam tak ada dalam menu kami"."""
    r, _ = turn(shop, "maggi sup ayam", dict(add("maggi sup"), unmatched=["ayam"]))
    assert got(r) == [("maggi sup", 1, ["ayam"])]
    assert "tak ada dalam menu" not in r["text"] and not r.get("speak")


def test_a_lone_ayam_elsewhere_is_something_she_missed_not_something_we_lack():
    """Bistro T62: "nasi goreng ayam satu nenas ribu dengan ayam" got "Maaf, ayam tak ada dalam menu kami"."""
    waiter = branches.engine("bistro").waiter
    r, _ = turn("bistro", "nasi goreng ayam satu nenas ribu dengan ayam",
                dict(add("nasi goreng ayam"), unmatched=["nenas ribu", "ayam"]))
    assert got(r) == [("nasi goreng ayam", 1, [])]
    assert "tak ada dalam menu" not in r["text"]
    assert waiter.MISSED_TEXT in r["text"] and r["speak"] == waiter.MISSED_TEXT
    assert "offer" not in r["state"]                       # no suggestion on top of a sentence she half heard


@pytest.mark.parametrize("shop", SHOPS)
def test_ayam_said_alone_is_asked_again(shop):
    r, _ = turn(shop, "ayam", {"intent": "unclear", "unmatched": ["ayam"]})
    assert "tak ada dalam menu" not in r["text"] and r["has_audio"] and r["order"] == []


@pytest.mark.parametrize("shop", SHOPS)
def test_a_dish_we_do_not_sell_is_still_said_so(shop):
    r, _ = turn(shop, "saya nak maggi king crab", {"intent": "unclear", "unmatched": ["maggi king crab"]})
    assert "maggi king crab tak ada dalam menu" in r["text"]


def test_part_of_a_sentence_that_could_not_be_read_is_owned_up_to():
    """Bistro T01: "... dengan teho sel5 ..." - two drinks were said, one was written, nothing was said about it."""
    waiter = branches.engine("bistro").waiter
    r, _ = turn("bistro", "nak teh o ais limau dengan teho sel5", dict(add("teh o limau ais"), unmatched=["teho sel5"]))
    assert got(r) == [("teh o limau ais", 1, [])]
    assert r["speak"] == waiter.MISSED_TEXT and "tak ada dalam menu" not in r["text"]


# ── an answer to her suggestion ──

def test_okey_heard_as_kan_is_taken_from_the_phones_other_reading():
    """Vista T36: asked "nak try roti canai telur?", the phone wrote "Kan" (and "Okey" as its second guess)."""
    order = [line("vista", "roti canai")]
    state = {"offer": {"offer": "roti telur", "mode": "swap", "trigger": "roti canai"}}
    r, _ = turn("vista", "Kan", {"answer_to_aisha": "yes"}, order, state, alts=["Kan", "Okey"])
    assert got(r) == [("roti telur", 1, [])]


def test_an_unclear_answer_adds_nothing_and_is_not_met_with_silence():
    order = [line("vista", "roti canai")]
    state = {"offer": {"offer": "roti telur", "mode": "swap", "trigger": "roti canai"}}
    r, _ = turn("vista", "Kan", {"answer_to_aisha": "yes"}, order, state, alts=["Kan"])
    assert got(r) == [("roti canai", 1, [])] and "offer" not in r["state"]
    assert r["has_audio"] and not r.get("quiet")


# ── "confirm" means send my order, not yes to an upgrade ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["confirm", "confirm confirm", "hantar", "ok confirm", "dah confirm", "confirm pesanan",
                                    "hantar order", "confirm order", "hantar pesanan"])
def test_confirm_is_not_a_yes_to_the_jumbo(shop, speech):
    waiter = branches.engine(shop).waiter
    order = [line(shop, "teh ais"), line(shop, "roti canai")]
    state = {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}}
    r = waiter.before(speech, copy.deepcopy(order), state)
    assert r is not None and got(r) == [("teh ais", 1, []), ("roti canai", 1, [])]
    assert r["action"] == "readback" and r["state"].get("awaiting") == "confirm"      # read back, then "betul?"


@pytest.mark.parametrize("speech", ["confirm", "hantar", "confirm pesanan"])
def test_confirm_with_nothing_asked_reads_the_order_back(speech):
    waiter = branches.engine("jakel").waiter
    r = waiter.before(speech, [line("jakel", "teh ais")], {})
    assert r["action"] == "readback"


@pytest.mark.parametrize("speech", ["confirm", "hantar", "confirm pesanan", "ok confirm"])
def test_confirm_after_the_read_back_sends_the_order(speech):
    waiter = branches.engine("jakel").waiter
    r = waiter.before(speech, [line("jakel", "teh ais")], {"awaiting": "confirm"})
    assert r["action"] == "confirm_order"


def test_water_confirm_confirm_reads_the_order_back():
    """Sek 7 T10: "water confirm confirm" after "nak upgrade?" was answered "Okey, takpe. Ada lagi tak?"."""
    order = [line("jakel", "teh ais")]
    state = {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}}
    r, _ = turn("jakel", "water confirm confirm", {"intent": "other", "answer_to_aisha": "no", "unmatched": ["water"]}, order, state)
    assert got(r) == [("teh ais", 1, [])] and r["action"] == "readback" and r["state"].get("awaiting") == "confirm"


@pytest.mark.parametrize("speech", ["jangan hantar lagi kejap", "belum confirm lagi tunggu kawan"])
def test_not_yet_is_not_a_confirm(speech):
    r, _ = turn("jakel", speech, {"intent": "other"}, [line("jakel", "teh ais")], {})
    assert r["action"] != "readback" and r["state"].get("awaiting") != "confirm"


# ── requests ──

def test_tak_nak_busy_is_tak_nak_biji():
    r, _ = turn("bistro", "teh o limau ais tak nak busy",
                {"ops": [{"op": "add", "item": "teh o limau ais", "qty": 1, "notes": ["tak nak biji"]}]})
    assert got(r) == [("teh o limau ais", 1, ["tak nak biji"])]


def test_teh_o_panas_tak_mahu_teh_o_limau_ais():
    """Sek 7 T03: "teo panas tamoteo limo ais" - the kitchen got Limau Ais instead of Teh O Limau Ais."""
    order = [line("jakel", "nasi goreng ayam mamak"), line("jakel", "teh o")]
    r, shown = turn("jakel", "teo panas tamoteo limo ais",
                    {"ops": [{"op": "remove", "item": "teh o"}, {"op": "add", "item": "teh o limau ais", "qty": 1, "notes": []}]}, order)
    assert "teh o panas tak mahu teh o limau ais" in shown
    assert got(r) == [("nasi goreng ayam mamak", 1, []), ("teh o limau ais", 1, [])]


# ── one sentence written down twice ──

@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("heard,once", [
    ("neh nasi goreng ayam neh nasi goreng ayam", "neh nasi goreng ayam"),
    ("teh tarik aisyah teh tarik aisyah", "teh tarik aisyah"),
    ("roti canai roti canai", "roti canai"),
    ("Teh tarik. Teh tarik.", "Teh tarik."),
    ("maggi goreng satu maggi goreng satu maggi goreng satu", "maggi goreng satu"),
])
def test_a_sentence_written_twice_over_is_read_once(shop, heard, once):
    assert branches.engine(shop).brain.hearing.fix(heard) == once


@pytest.mark.parametrize("shop", SHOPS)
@pytest.mark.parametrize("speech", ["teh tarik dua teh ais dua", "roti canai satu roti telur satu", "milo milo ais",
                                    "nasi goreng ayam satu teh o ais satu", "teh tarik dua", "satu satu"])
def test_a_sentence_that_only_shares_words_is_not_cut(shop, speech):
    assert branches.engine(shop).brain.hearing.fix(speech) == speech


def test_a_repeated_order_is_not_counted_as_two():
    """Bistro T64: "teh tarik aisyah teh tarik aisyah" is one teh tarik, whatever the AI makes of it."""
    r, shown = turn("bistro", "teh tarik aisyah teh tarik aisyah", add("teh tarik"))
    assert '"teh tarik aisyah"' in shown and "aisyah teh" not in shown
    assert got(r) == [("teh tarik", 1, [])]


def test_repeating_a_dish_already_written_is_answered_not_doubled_or_ignored():
    """Bistro T62: told "ayam tak ada", the customer said "neh nasi goreng ayam neh nasi goreng ayam" and the
    order became 2 x Nasi Goreng Ayam; the table then gave up. Now: it is already written, and she says so."""
    order = [line("bistro", "nasi goreng ayam")]
    for intent in ("other", "unclear", "order"):
        r, shown = turn("bistro", "neh nasi goreng ayam neh nasi goreng ayam", {"intent": intent}, order)
        assert got(r) == [("nasi goreng ayam", 1, [])]
        assert r["text"].startswith("Dah ada dalam pesanan: Nasi Goreng Ayam.")
        assert not r.get("quiet") and r["has_audio"]


# ── the customer page ──

def test_a_tap_on_confirm_is_sent_at_once_and_never_mixed_with_heard_words():
    """Sek 7 T19: Confirm tapped while Aisha was still talking did nothing until the phone next heard a sound
    ("nenek"), and that sound was then sent as the confirmation."""
    html = open("static/voice.html").read()
    assert "confirmTapped" not in html
    assert "await processMessage('confirm pesanan', [], { confirmed: true });" in html
    assert "stopVoice();" in html and "function stopVoice()" in html
    assert "if (confirmed) payload.confirmed = true;" in html
    assert "if (confirmed || !(pendingTranscript && pendingTranscript.confirmed))" in html


def test_a_phone_voice_that_never_finishes_cannot_leave_aisha_stuck():
    html = open("static/voice.html").read()
    speak = html[html.index("function speakTTS(text)"):html.index("// ===== CHAT UI =====")]
    assert "const guard = setTimeout(" in speak and "2500 + 90 * String(text).length" in speak
    assert "utt.onend = done;" in speak and "utt.onerror = done;" in speak


def test_the_record_keeps_how_the_ai_read_an_answer():
    import record
    assert record.init()
    record.save("jakel", "T10", "water confirm confirm", [], {"ops": [], "intent": "other", "answer_to_aisha": "no", "_by": "t"},
                {"order": [], "text": "Okey."})
    row = next(r for r in record.recent(branch="jakel") if r["heard"] == "water confirm confirm")
    assert row["ai"]["answer_to_aisha"] == "no"
