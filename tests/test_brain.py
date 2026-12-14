"""Aisha writes down whatever the customer says: notes, changes, removals."""
import pytest
import brain
import waiter


def line(name, qty=1, mods=()):
    return {"name": name.title(), "qty": qty, "price": brain.MENU[name]["price"], "modifiers": list(mods)}


def U(ops=(), ans=None, intent="order", order_note=None, unmatched=(), answer=None):
    return {"ops": list(ops), "answer_to_aisha": ans, "intent": intent, "order_note": order_note,
            "unmatched": list(unmatched), "answer": answer}


def names(order):
    return [(i["name"].lower(), i["qty"], i["modifiers"]) for i in order]


def test_remark_about_item_already_ordered_is_a_note_not_a_second_item():
    order = [line("roti canai"), line("roti telur bawang")]
    r = waiter.respond(U([{"op": "note", "item": "roti telur bawang", "notes": ["bawang sikit"]}]), order, {}, "")
    assert names(r["order"]) == [("roti canai", 1, []), ("roti telur bawang", 1, ["bawang sikit"])]
    assert "bawang sikit" in r["text"]
    assert r["action"] == "sync"


def test_free_text_notes_are_kept_word_for_word():
    r = waiter.respond(U([{"op": "add", "item": "maggi goreng", "qty": 1,
                           "notes": ["tak nak taugeh", "telur asing", "pedas gila"]}]), [], {}, "")
    assert r["order"][0]["modifiers"] == ["tak nak taugeh", "telur asing", "pedas gila"]
    assert "pedas gila" in r["text"]


def test_same_item_with_different_notes_stays_on_separate_lines():
    ops = [{"op": "add", "item": "teh ais", "qty": 1, "notes": ["kurang manis"]},
           {"op": "add", "item": "teh ais", "qty": 1, "notes": []}]
    r = waiter.respond(U(ops), [], {}, "")
    assert names(r["order"]) == [("teh ais", 1, ["kurang manis"]), ("teh ais", 1, [])]


def test_change_quantity_remove_and_replace():
    order = [line("teh ais", 2), line("nasi goreng kampung")]
    r = waiter.respond(U([{"op": "set_qty", "item": "teh ais", "qty": 1}]), order, {}, "")
    assert names(r["order"])[0] == ("teh ais", 1, [])
    r = waiter.respond(U([{"op": "remove", "item": "nasi goreng kampung"}]), order, {}, "")
    assert [n[0] for n in names(r["order"])] == ["teh ais"]
    r = waiter.respond(U([{"op": "replace", "item": "teh ais", "with": "teh o ais"}]), order, {}, "")
    assert names(r["order"])[0][:2] == ("teh o ais", 2)


def test_whole_order_note_is_kept_until_the_order_is_sent():
    order = [line("teh ais")]
    state = {}
    r = waiter.respond(U(order_note="semua bungkus", intent="other"), order, state, "")
    assert r["order_note"] == "semua bungkus" and "bungkus" in r["text"]
    state = r["state"]
    r = waiter.respond(U(intent="done"), order, state, "")           # drink already there -> read back
    assert r["order_note"] == "semua bungkus"
    r = waiter.respond(U(ans="yes", intent="done"), order, r["state"], "")
    assert r["action"] == "confirm_order" and r["order_note"] == "semua bungkus" and r["state"] == {}


def test_item_not_on_menu_is_said_and_never_added():
    r = waiter.respond(U(unmatched=["pizza"], intent="unclear"), [], {}, "")
    assert r["order"] == [] and "pizza" in r["text"].lower()
    r = waiter.respond(U([{"op": "add", "item": "pizza hawaiian", "qty": 1}]), [], {}, "")
    assert r["order"] == []


def test_question_gets_an_answer_and_order_is_untouched():
    order = [line("teh ais")]
    r = waiter.respond(U(intent="question", answer="Roti canai RM1.70."), order, {}, "")
    assert r["text"] == "Roti canai RM1.70." and names(r["order"]) == [("teh ais", 1, [])]


def test_no_to_a_suggestion_but_orders_something_else():
    order = [line("roti canai")]
    state = {"offer": {"offer": "roti telur", "mode": "swap", "trigger": "roti canai"}}
    r = waiter.respond(U([{"op": "add", "item": "teh o ais", "qty": 1}], ans="no"), order, state, "")
    assert [n[0] for n in names(r["order"])] == ["roti canai", "teh o ais"]
    assert r["state"].get("declined") is True


def test_yes_to_a_suggestion_swaps_the_item():
    order = [line("roti canai", 2)]
    state = {"offer": {"offer": "roti telur", "mode": "swap", "trigger": "roti canai"}}
    r = waiter.respond(U(ans="yes"), order, state, "")
    assert names(r["order"]) == [("roti telur", 2, [])]


def test_yes_no_only_counts_when_nothing_else_was_said():
    assert waiter.yes_no("ya boleh") == "yes"
    assert waiter.yes_no("tak payah la") == "no"
    assert waiter.yes_no("ya tambah teh ais satu") is None
    assert waiter.yes_no("tak nak, bagi teh o ais satu") is None
    assert waiter.yes_no("roti telur tu boleh bawang sikit tak") is None


def test_understand_survives_a_broken_ai_reply():
    class Bad:
        class chat:
            class completions:
                @staticmethod
                def create(**kw):
                    raise RuntimeError("down")
    assert brain.understand("teh ais", [], [], None, [("x", Bad, "m")]) is None


@pytest.mark.parametrize("ai_item,speech,want,notes", [
    ("kopi panas", "kopi o panas dua", "kopi o", []),          # found on 14 Dec: the "o" was lost
    ("kopi o panas", "kopi o panas dua", "kopi o", ["panas"]),
    ("kopi panas", "kopi c panas", "kopi c", []),
    ("milo panas", "milo o panas", "milo o", []),
    ("kopi panas", "kopi panas dua", "kopi panas", []),        # really said: left alone
    ("kopi ais", "kopi o ais", "kopi o ais", []),
])
def test_o_and_c_are_part_of_the_drink(ai_item, speech, want, notes):
    import brain
    d = brain.check({"intent": "order", "ops": [{"op": "add", "item": ai_item, "qty": 2, "notes": []}], "unmatched": []},
                    speech, [], [])
    assert [(o["item"], o.get("notes") or []) for o in d["ops"]] == [(want, notes)]
    import hearing
    assert not [h for h in hearing.hints(speech) if h[1] in ("kopi panas", "milo panas")]
