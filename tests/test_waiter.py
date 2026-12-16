"""Aisha's waiter manners: one follow-up per turn, honest suggestions,
drink offer, read-back before sending."""
import io
import wave

import pytest

import waiter


@pytest.fixture
def client():
    from fastapi.testclient import TestClient
    import main
    return TestClient(main.app)


def item(name, qty=1):
    from order_engine import MENU
    return {"name": name.title(), "qty": qty, "price": MENU[name]["price"], "modifiers": []}


def added(names, order=None, qty=1):
    new = [item(n, qty) for n in names]
    order = (order or []) + new
    return {"text": "x", "audio_matches": [{"audio_path": "/audio/wavs/0043.wav"}], "has_audio": True,
            "action": "add_items", "new_items": new, "order": order, "total": 0,
            "upsell": {"suggestions": [{"upsell_item": "whatever"}]}}


def clips_of(r):
    return r["audio_matches"][0]["audio_path"].split("c=")[1].split(",")


def test_library_is_complete():
    assert len(waiter.ITEM_CLIP) >= 225
    for cid in list(waiter.ITEM_CLIP.values()) + [s["clip"] for s in waiter.SUGGESTIONS]:
        assert (waiter.CLIP_DIR / f"{cid}.wav").exists(), cid
    for s in waiter.SUGGESTIONS:
        from order_engine import MENU
        assert s["offer"] in MENU


def test_add_one_item_gets_single_suggestion_not_ada_lagi():
    st = {}
    r = waiter.after(added(["roti canai"]), "roti canai satu", st)
    c = clips_of(r)
    assert c[1] == "item_roti_canai"
    assert c[-1].startswith("sug_roti_canai")
    assert not any(x.startswith("more_") for x in c)
    assert r["state"]["offer"] == {"offer": "roti telur", "mode": "swap", "trigger": "roti canai"}
    assert "upsell" not in r and "/audio/wavs/" not in str(r["audio_matches"])
    assert "Roti Canai" in r["text"] and "roti canai telur" in r["text"].lower()


def test_quantity_is_spoken():
    r = waiter.after(added(["teh tarik"], qty=2), "teh tarik dua", {"declined": True})
    c = clips_of(r)
    assert c[1:3] == ["item_teh_tarik", "num_2"] and c[-1].startswith("more_")


def test_several_items_no_suggestion():
    r = waiter.after(added(["roti canai", "teh ais"]), "roti canai dan teh ais", {})
    assert "offer" not in r["state"] and clips_of(r)[-1].startswith("more_")


def test_yes_swaps_instead_of_adding():
    st = {}
    r = waiter.after(added(["roti canai"], qty=2), "roti canai dua", st)
    r2 = waiter.before("ya boleh", r["order"], r["state"])
    assert [i["name"] for i in r2["order"]] == ["Roti Telur"]
    assert r2["order"][0]["qty"] == 2
    assert r2["action"] == "add_items" and r2["upsell_accepted"]
    assert "item_roti_telur" in clips_of(r2)


def test_no_stops_further_suggestions():
    r = waiter.after(added(["roti canai"]), "roti canai", {})
    r2 = waiter.before("takpe", r["order"], r["state"])
    assert r2["action"] == "upsell_declined" and clips_of(r2)[0] == "takpe"
    assert [i["name"] for i in r2["order"]] == ["Roti Canai"]
    r3 = waiter.after(added(["teh ais"], r2["order"]), "teh ais", r2["state"])
    assert "offer" not in r3["state"]


def test_other_reply_to_suggestion_falls_through():
    r = waiter.after(added(["roti canai"]), "roti canai", {})
    st = r["state"]
    assert waiter.before("teh tarik satu", r["order"], st) is None
    assert "offer" in st                     # kept so the AI knows what Aisha had asked
    waiter.after(added(["teh tarik"], r["order"]), "teh tarik satu", st)
    assert st.get("offer", {}).get("trigger") != "roti canai"


def test_bare_no_with_nothing_asked_means_finished_not_cancel():
    order = [item("roti canai"), item("teh tarik")]
    r = waiter.before("tak nak", order, {})
    assert r["action"] == "readback" and len(r["order"]) == 2


def test_never_suggest_what_is_ordered_and_cap_two():
    order = [item("roti telur")]
    r = waiter.after(added(["roti canai"], order), "roti canai", {})
    assert "offer" not in r["state"]
    r = waiter.after(added(["roti canai"]), "roti canai", {"n_sug": 2})
    assert "offer" not in r["state"]


def test_pairing_drink_is_added_not_swapped():
    r = waiter.after(added(["naan butter"]), "naan butter", {})
    assert r["state"]["offer"]["mode"] == "add"
    r2 = waiter.before("boleh", r["order"], r["state"])
    assert [i["name"] for i in r2["order"]] == ["Naan Butter", "Teh Tarik"]


def test_closing_flow_drink_then_readback_then_send():
    order = [item("roti canai", 2)]
    done = {"action": "confirm_order", "order": order, "new_items": [], "text": "x"}
    r = waiter.after(done, "tu je", {})
    assert r["action"] == "ask_drink" and clips_of(r) == ["add_drink"]
    r2 = waiter.before("tak", order, r["state"])
    assert r2["action"] == "readback"
    assert clips_of(r2) == ["readback", "item_roti_canai", "num_2", "is_correct"]
    assert "Roti Canai 2" in r2["text"]
    r3 = waiter.before("betul", order, r2["state"])
    assert r3["action"] == "confirm_order" and r3["order"] == order
    assert clips_of(r3) == ["sent_kitchen", "wait", "thanks"]
    assert r3["state"] == {}


def test_with_drink_goes_straight_to_readback_and_no_keeps_order_open():
    order = [item("roti canai"), item("teh ais")]
    r = waiter.after({"action": "confirm_order", "order": order, "new_items": []}, "itu sahaja", {})
    assert r["action"] == "readback"
    r2 = waiter.before("salah", order, r["state"])
    assert r2["order"] == order and clips_of(r2) == ["which_one"]      # asks which one is wrong
    assert "awaiting" not in r2["state"]                               # and does not send anything


def U(**kw):
    d = {"ops": [], "answer_to_aisha": None, "intent": "order", "order_note": None, "unmatched": [], "answer": None, "_by": "test"}
    d.update(kw)
    return d


def test_a_bare_salah_never_closes_or_sends_the_order():
    order = [item("roti canai"), item("teh ais")]
    for said in ("salah", "bukan", "eh salah la", "bukan tu", "silap", "tak betul"):
        assert waiter.yes_no(said) == "wrong", said
        r = waiter.before(said, order, {})
        assert r["order"] == order and clips_of(r) == ["which_one"], said
        assert r["action"] not in ("readback", "ask_drink", "confirm_order"), said
    assert waiter.yes_no("bukan teh ais, teh o ais") is None           # more words: the AI reads them
    assert waiter.yes_no("tak ada salah") is None
    assert waiter.yes_no("betul") == "yes" and waiter.yes_no("tak") == "no" and waiter.yes_no("tu je") == "done"


def test_bukan_to_a_suggestion_is_just_a_no_but_salah_is_about_the_order():
    order = [item("teh ais")]
    offer = {"offer": "teh ais jumbo", "mode": "swap", "trigger": "teh ais"}
    r = waiter.before("bukan", order, {"offer": dict(offer)})
    assert r["order"] == order and clips_of(r)[0] == "takpe"
    r = waiter.before("eh salah", order, {"offer": dict(offer)})
    assert r["order"] == order and clips_of(r) == ["which_one"] and r["state"].get("declined") is True


def test_background_talk_is_not_answered_aloud_and_keeps_the_question_open():
    order = [item("roti canai"), item("teh ais")]
    r = waiter.respond(U(intent="other"), order, {"awaiting": "confirm"}, "kau nak pergi mana lepas ni")
    assert r["order"] == order and r["audio_matches"] == [] and r["quiet"] is True and r["text"]
    assert r["state"]["awaiting"] == "confirm"                         # "Betul ke pesanan ni?" still stands
    assert waiter.before("betul", order, r["state"])["action"] == "confirm_order"


def test_aisha_stops_repeating_sorry_at_a_noisy_table():
    order, state, spoke = [item("roti canai")], {}, []
    for _ in range(4):
        r = waiter.respond(U(intent="unclear"), order, state, "saya nak yang tu")
        state = r["state"]
        spoke.append(bool(r["audio_matches"]))
    assert spoke == [True, True, False, False]
    r = waiter.respond(U(ops=[{"op": "add", "item": "teh ais", "qty": 1, "notes": []}]), order, state, "teh ais")
    assert "unclear_n" not in r["state"]
    r = waiter.respond(U(intent="unclear"), r["order"], r["state"], "saya nak yang tu")
    assert r["audio_matches"]                                          # after a good turn she speaks again


def test_confirm_button_sends_directly():
    order = [item("roti canai")]
    r = waiter.before("confirm pesanan", order, {}, confirmed=True)
    assert r["action"] == "confirm_order"


def test_empty_order_cannot_be_sent():
    r = waiter.after({"action": "confirm_order", "order": [], "new_items": []}, "tu je", {})
    assert r["action"] == "none"


def test_unclear_and_free_talk_never_use_old_recordings():
    r = waiter.after({"action": "unclear", "order": [], "text": "x", "audio_matches": [{"audio_path": "/audio/wavs/0001.wav"}]}, "bla", {})
    assert clips_of(r)[0].startswith("unclear_")
    r = waiter.after({"action": "greeting", "order": [], "text": "RM1.50", "audio_matches": [{"audio_path": "/audio/wavs/0001.wav"}]}, "berapa harga", {})
    assert r["audio_matches"] == [] and r["text"] == "RM1.50"


def test_render_joins_clips_into_one_wav():
    audio = waiter.render("ack_catat,item_roti_canai,num_2,more_1")
    with wave.open(io.BytesIO(audio)) as w:
        assert w.getframerate() == 22050 and w.getnframes() / 22050 > 2.0
    assert waiter.render("nope,../../etc/passwd") is None


def test_endpoints(client):
    r = client.get("/api/voice/say?c=ack_catat,item_roti_canai")
    assert r.status_code == 200 and r.headers["content-type"] == "audio/wav"
    assert client.get("/api/voice/say?c=bogus").status_code == 404
    g = client.get("/api/voice/greeting").json()
    assert g["has_audio"] and g["audio_matches"][0]["audio_path"].startswith("/api/voice/say?c=greet_")
    r = client.post("/api/voice/chat", json={"message": "confirm pesanan", "confirmed": True, "table_number": "T01",
                                             "order": [item("roti canai")], "state": {}})
    assert r.json()["action"] == "confirm_order"


def test_cooking_notes_are_kept_and_shown():
    from menu_validator import notes_in_speech, all_modifier_phrases
    said = "saya nak kuetiau goreng basah tak nak sayur"
    assert notes_in_speech(said, "kuey teow goreng basah") == ["tak nak sayur"]
    assert notes_in_speech("teh tarik dua", "teh tarik") == []          # words of the item name are not notes
    left = said
    for m in all_modifier_phrases():
        left = left.replace(m, " ")
    assert "tak nak" not in left                                         # so it is not mistaken for a cancel
    it = item("kuey teow goreng basah")
    it["modifiers"] = ["tak nak sayur"]
    r = waiter.after({"action": "add_items", "new_items": [it], "order": [it], "text": "x"}, said, {"declined": True})
    assert "Kuey Teow Goreng Basah (tak nak sayur)" in r["text"]
