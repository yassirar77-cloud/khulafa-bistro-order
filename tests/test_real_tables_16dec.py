"""What real tables said on 16 Dec 2026 (the first day with four shops), replayed with the AI's own
answers from that day's record. Each test is a mistake a customer met; the last ones make sure the
new checks leave ordinary orders alone."""
import json

import pytest

import branches
import hearing
import notes_guard
import waiter


def ai(answer):
    """A stand-in for the AI service that always gives this answer (as it did on the day)."""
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


def hear(branch, speech, answer, order=(), asked=None):
    eng = branches.engine(branch)
    client = ai(dict({"ops": [], "answer_to_aisha": None, "intent": "order", "order_note": None,
                      "unmatched": [], "answer": None}, **answer))
    out = eng.brain.understand(speech, [], list(order), asked, [("test", client, "m")])
    return eng, out, client


def turn(branch, speech, answer, order=(), state=None):
    state = {} if state is None else state
    eng = branches.engine(branch)
    _, out, _ = hear(branch, speech, answer, order, eng.waiter.asked(state))
    return eng.waiter.respond(out, list(order), state, speech)


def line(branch, name, qty=1, mods=()):
    menu = branches.engine(branch).order_engine.MENU
    return {"name": name.title(), "qty": qty, "price": menu[name]["price"], "modifiers": list(mods)}


def got(r):
    return [(i["name"].lower(), i["qty"], i["modifiers"]) for i in r["order"]]


# ── mis-heard words, put right before anyone reads the sentence ──

@pytest.mark.parametrize("heard,really", [
    ("saya nak kuetiau goreng ayam dengan minggu ring", "saya nak kuetiau goreng ayam dengan maggi goreng"),
    ("saya nak maggi goreng tanah sayur kurang pedas", "saya nak maggi goreng tak nak sayur kurang pedas"),
    ("deoiz", "teh o ais"), ("tehovic maggie goreng", "teh o ais maggie goreng"),
    ("saya mahu teo waiz", "saya mahu teh o ais"), ("theopanas", "teh o panas"),
    ("meja 10 nasi goreng ayam teo panasz", "meja 10 nasi goreng ayam teh o panas"),
    ("saya nak nancy's mozzarella dengan tandoori ayam", "saya nak naan cheese mozzarella dengan tandoori ayam"),
    ("saya nak order ti dengan maggi goreng", "saya nak order teh dengan maggi goreng"),
])
def test_todays_mishearings_are_put_right(heard, really):
    assert hearing.fix(heard) == really


@pytest.mark.parametrize("said", [
    "roti canai satu teh tarik dua", "onion ring satu", "tak nak kacang tanah", "teh o ais limau", "roti telur bawang",
    "nasi goreng kampung tak nak pedas", "milo ais kurang manis", "Teh O Ais satu",
])
def test_ordinary_sentences_are_not_touched(said):
    assert hearing.fix(said) == said


def test_the_ai_is_shown_the_corrected_sentence():
    _, _, client = hear("vista", "saya nak kuetiau goreng ayam dengan minggu ring",
                        {"ops": [{"op": "add", "item": "kuey teow goreng ayam", "qty": 1, "notes": []},
                                 {"op": "add", "item": "maggi goreng", "qty": 1, "notes": []}]})
    assert 'CUSTOMER SAID: "saya nak kuetiau goreng ayam dengan maggi goreng"' in client.said_to_ai[0]


# ── a word the customer never said is not added to the dish ──

def test_plain_maggi_goreng_is_not_written_as_pattaya():
    """Vista T13: RM9 Maggi Goreng Pattaya for a customer who asked for Maggi Goreng (RM6), and "tak nak sayur" lost."""
    r = turn("vista", "saya nak maggi goreng tanah sayur kurang pedas di wis limau",
             {"ops": [{"op": "add", "item": "maggi goreng pattaya", "qty": 1, "notes": ["kurang pedas", "di wis limau"]}]})
    (name, qty, notes), = got(r)
    assert (name, qty) == ("maggi goreng", 1) and r["order"][0]["price"] == 6.0
    assert "tak nak sayur" in notes and "kurang pedas" in notes


def test_ti_is_tea_not_iced_tea():
    """Bistro T70: "ti dengan maggi goreng kurang sayur" was written as Teh Ais."""
    r = turn("bistro", "saya nak order ti dengan maggi goreng kurang sayur",
             {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": []},
                      {"op": "add", "item": "maggi goreng", "qty": 1, "notes": ["kurang sayur"]}]})
    assert got(r) == [("teh", 1, []), ("maggi goreng", 1, ["kurang sayur"])]


def test_teh_o_panas_is_not_iced_tea():
    """Sek 7 T03: "theopanas" was written as Teh Ais, then offered a jumbo."""
    r = turn("jakel", "theopanas", {"ops": [{"op": "add", "item": "teh ais", "qty": 1, "notes": []}]})
    assert [n for n, _, _ in got(r)] == ["teh o"]


@pytest.mark.parametrize("speech,item", [
    ("teh beng satu", "teh ais"),                    # "beng" is how an iced drink is asked for
    ("iced tea satu", "teh ais"),
    ("teh tari satu", "teh tarik"),                  # a mis-heard word is not an unsaid word
    ("maggi goreng pattaya satu", "maggi goreng pattaya"),
    ("roti canai satu", "roti canai"),
])
def test_what_was_really_said_is_left_alone(speech, item):
    r = turn("bistro", speech, {"ops": [{"op": "add", "item": item, "qty": 1, "notes": []}]})
    assert [n for n, _, _ in got(r)] == [item]


def test_a_word_heard_in_another_hearing_counts_as_said():
    eng = branches.engine("bistro")
    data = {"ops": [{"op": "add", "item": "maggi goreng pattaya", "qty": 1, "notes": []}], "intent": "order",
            "answer_to_aisha": None, "order_note": None, "unmatched": []}
    out = eng.brain.check(data, "maggi goreng pataya", [{"text": "maggi goreng pattaya"}], [])
    assert out["ops"][0]["item"] == "maggi goreng pattaya"


# ── nothing is taken off or swapped unless the customer asks ──

def test_repeating_the_order_does_not_swap_a_dish():
    """Sek 7 T03: the customer repeated "nasi goreng ayam, teh o panas" and the nasi goreng became Ayam Goreng."""
    order = [line("jakel", "nasi goreng ayam mamak"), line("jakel", "teh o", mods=["panas"])]
    r = turn("jakel", "sublu devil nasi goreng ayam teo panas",
             {"ops": [{"op": "replace", "item": "nasi goreng ayam mamak", "with": "ayam goreng", "qty": None, "notes": []},
                      {"op": "note", "item": "teh o", "notes": ["panas"]}], "unmatched": ["sublu devil"]}, order)
    assert got(r) == [("nasi goreng ayam mamak", 1, []), ("teh o", 1, ["panas"])]


def test_a_dish_named_with_no_change_word_is_added_beside_the_old_one():
    order = [line("bistro", "teh ais")]
    r = turn("bistro", "teh o ais satu", {"ops": [{"op": "replace", "item": "teh ais", "with": "teh o ais"}]}, order)
    assert got(r) == [("teh ais", 1, []), ("teh o ais", 1, [])]


def test_nothing_is_removed_without_being_asked():
    order = [line("bistro", "roti canai"), line("bistro", "teh ais")]
    r = turn("bistro", "roti canai teh ais", {"ops": [{"op": "remove", "item": "teh ais", "qty": None}]}, order)
    assert got(r) == [("roti canai", 1, []), ("teh ais", 1, [])]
    r = turn("bistro", "roti canai", {"ops": [{"op": "clear"}]}, order)
    assert len(r["order"]) == 2


@pytest.mark.parametrize("speech,ops,want", [
    ("tukar teh ais jadi teh o ais", [{"op": "replace", "item": "teh ais", "with": "teh o ais"}], ["roti canai", "teh o ais"]),
    ("teh ais tu jadikan teh o ais", [{"op": "replace", "item": "teh ais", "with": "teh o ais"}], ["roti canai", "teh o ais"]),
    ("cancel teh ais", [{"op": "remove", "item": "teh ais", "qty": None}], ["roti canai"]),
    ("tak jadi roti canai", [{"op": "remove", "item": "roti canai", "qty": None}], ["teh ais"]),
    ("buang teh ais tu", [{"op": "remove", "item": "teh ais", "qty": None}], ["roti canai"]),
    ("bukan teh ais, teh o ais", [{"op": "replace", "item": "teh ais", "with": "teh o ais"}], ["roti canai", "teh o ais"]),
    ("batal semua", [{"op": "clear"}], []),
])
def test_asked_for_changes_still_work(speech, ops, want):
    order = [line("bistro", "roti canai"), line("bistro", "teh ais")]
    r = turn("bistro", speech, {"ops": ops}, order)
    assert [n for n, _, _ in got(r)] == want


def test_after_which_one_is_wrong_naming_the_item_is_enough():
    order = [line("bistro", "roti canai"), line("bistro", "teh ais")]
    asked = waiter.before("salah", order, {})
    assert asked["state"].get("fixing") and waiter.asked(asked["state"])
    r = turn("bistro", "teh ais", {"ops": [{"op": "remove", "item": "teh ais", "qty": None}]}, order, asked["state"])
    assert [n for n, _, _ in got(r)] == ["roti canai"]
    assert "fixing" not in r["state"]


# ── a suggestion is only taken on a clear yes ──

def test_saya_mahu_order_is_not_a_yes_to_the_jumbo():
    """Sek 7 T03: after "nak upgrade?", "saya mahu order boleh" turned Teh Ais into Teh Ais Jumbo (RM5.90)."""
    order = [line("jakel", "teh ais")]
    state = {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}}
    r = turn("jakel", "saya mahu order boleh", {"answer_to_aisha": "yes"}, order, state)
    assert got(r) == [("teh ais", 1, [])]
    assert "offer" not in r["state"]
    assert r["has_audio"] and not r.get("quiet")          # she moves on out loud ("Ada lagi tak?"), not in silence


@pytest.mark.parametrize("speech", ["boleh juga bagi yang jumbo", "ok upgrade jumbo la", "saya nak yang jumbo tu",
                                    "ya boleh tambah", "ha boleh boleh la kak"])
def test_a_clear_yes_in_a_longer_sentence_still_counts(speech):
    order = [line("jakel", "teh ais")]
    state = {"offer": {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}}
    r = turn("jakel", speech, {"answer_to_aisha": "yes"}, order, state)
    assert got(r) == [("teh ais jumbo", 1, [])]


# ── a dish named plainly is written down ──

def test_a_named_dish_is_not_answered_as_a_question():
    """Sek 7 T03: "... manis maggi goreng ayam" got a price as an answer and nothing was written."""
    r = turn("jakel", "cara kau orang manis maggi goreng ayam",
             {"intent": "question", "answer": "Maggi goreng ayam di sini RM10.50."})
    assert [(n, q) for n, q, _ in got(r)] == [("maggi goreng ayam", 1)]


@pytest.mark.parametrize("speech", ["berapa harga maggi goreng ayam", "maggi goreng ayam pedas tak", "ada nasi goreng kampung ke",
                                    "nasi goreng kampung tu besar ke"])
def test_real_questions_are_still_answered_not_ordered(speech):
    r = turn("bistro", speech, {"intent": "question", "answer": "RM10.50."})
    assert r["order"] == [] and "10.50" in r["text"]


# ── notes ──

def test_kurang_kurang_manis_is_one_note():
    """Sek 7 T11: "teh tarik kurang-kurang manis" was written with the made-up note "tarik kurang"."""
    said = "china roti canai garing tak nak minyak nagaring dengan teh tarik kurang-kurang manis"
    assert "tarik kurang" not in [text for _, text, _, _ in notes_guard.requests(said)]
    r = turn("jakel", said, {"ops": [{"op": "add", "item": "roti canai", "qty": 1, "notes": ["garing", "tak nak minyak"]},
                                     {"op": "add", "item": "teh tarik", "qty": 1, "notes": ["kurang manis"]}]})
    assert got(r) == [("roti canai", 1, ["garing", "tak nak minyak"]), ("teh tarik", 1, ["kurang manis"])]


@pytest.mark.parametrize("branch", ["bistro", "vista", "sek6", "jakel", "signature"])
def test_tak_nak_sayur_is_kept_at_every_shop(branch):
    """Three of the shops sell "sayur" as a dish of its own; "maggi goreng tak nak sayur" is still a remark."""
    r = turn(branch, "maggi goreng tak nak sayur kurang pedas", {"ops": [{"op": "add", "item": "maggi goreng", "qty": 1, "notes": []}]})
    assert got(r) == [("maggi goreng", 1, ["tak nak sayur", "kurang pedas"])]
    r = turn(branch, "teh o ais tak nak limau", {"ops": [{"op": "add", "item": "teh o ais", "qty": 1, "notes": []}]})
    assert got(r) == [("teh o ais", 1, ["tak nak limau"])]


def test_an_ordered_side_dish_can_still_be_cancelled_by_name():
    order = [line("vista", "maggi goreng"), line("vista", "sayur")]
    r = turn("vista", "tak nak sayur", {"ops": [{"op": "remove", "item": "sayur", "qty": None}]}, order)
    assert got(r) == [("maggi goreng", 1, [])]


def test_maggi_goreng_is_not_written_as_another_noodle():
    """Found while checking the fix against the real AI: "maggi goreng" came back as Mee Goreng Mamak."""
    r = turn("bistro", "saya nak order ti dengan maggi goreng kurang sayur",
             {"ops": [{"op": "add", "item": "teh", "qty": 1, "notes": []},
                      {"op": "add", "item": "mee goreng mamak", "qty": 1, "notes": ["kurang sayur"]}]})
    assert got(r) == [("teh", 1, []), ("maggi goreng", 1, ["kurang sayur"])]


def test_both_noodles_said_both_written():
    r = turn("bistro", "maggi goreng satu mee goreng mamak satu",
             {"ops": [{"op": "add", "item": "maggi goreng", "qty": 1, "notes": []},
                      {"op": "add", "item": "mee goreng mamak", "qty": 1, "notes": []}]})
    assert [n for n, _, _ in got(r)] == ["maggi goreng", "mee goreng mamak"]


def test_the_shops_own_name_for_a_dish_is_still_used():
    """Sek 7 has no plain "nasi goreng ayam": the AI's "nasi goreng ayam mamak" stays."""
    r = turn("jakel", "nasi goreng ayam satu", {"ops": [{"op": "add", "item": "nasi goreng ayam mamak", "qty": 1, "notes": []}]})
    assert got(r) == [("nasi goreng ayam mamak", 1, [])]


def test_repeating_a_dish_does_not_add_a_different_one_from_its_words():
    """The real AI, given the corrected sentence, added Ayam Goreng out of "nasi goreng ayam"."""
    order = [line("jakel", "nasi goreng ayam mamak"), line("jakel", "teh o", mods=["panas"])]
    r = turn("jakel", "sublu devil nasi goreng ayam teo panas",
             {"ops": [{"op": "add", "item": "ayam goreng", "qty": 1, "notes": []}], "unmatched": ["sublu devil"]}, order)
    assert got(r) == [("nasi goreng ayam mamak", 1, []), ("teh o", 1, ["panas"])]
    # asked for by name, it is added
    r = turn("jakel", "ayam goreng satu", {"ops": [{"op": "add", "item": "ayam goreng", "qty": 1, "notes": []}]}, order)
    assert [n for n, _, _ in got(r)][-1] == "ayam goreng"
    # one more of the same dish is still one more
    r = turn("jakel", "nasi goreng ayam satu lagi", {"ops": [{"op": "add", "item": "nasi goreng ayam mamak", "qty": 1, "notes": []}]}, order)
    assert got(r)[0] == ("nasi goreng ayam mamak", 2, [])
