"""Mis-heard menu words become the right item, and no request is ever lost."""
import copy

import hearing
import notes_guard


def data(ops, **kw):
    d = {"ops": copy.deepcopy(ops), "intent": "order", "answer_to_aisha": None, "order_note": None, "unmatched": []}
    d.update(kw)
    return d


# ── sound-alike menu words ──

def test_lima_ais_is_heard_as_limau_ais():
    assert hearing.hints("saya nak barli panas dengan lima ais tak nak biji") == [("lima ais", "limau ais")]
    assert hearing.hints("teh o lima ais dua") == [("teh o lima ais", "teh o limau ais")]
    assert hearing.lima_reading("barli panas dengan lima ais") == "limau"


def test_lima_stays_a_number_when_it_counts_items():
    for said in ("teh ais lima", "lima teh ais", "roti canai lima teh tarik lima", "limau ais lima", "lima ais kosong"):
        assert hearing.hints(said) == [], said
        assert hearing.lima_reading(said) == "number", said
    assert hearing.lima_reading("lima lima ais") == "both"
    assert hearing.lima_reading("teh ais satu") is None


def test_known_mishearings_point_to_the_menu_item():
    want = {
        "Tertarik lagi": "teh tarik", "bali ais satu": "barli ais", "the tarik dua": "teh tarik",
        "teh si ais satu": "teh c ais", "megi goreng basa satu": "maggi goreng basah",
        "saya nak kuetiau goreng bahasa": "kuey teow goreng basah", "milo ice satu": "milo ais",
        "copy o satu": "kopi o", "roti canal satu": "roti canai", "mihun goreng satu": "bihun goreng",
    }
    for said, item in want.items():
        assert item in [m for _, m in hearing.hints(said)], said


def test_plain_sentences_get_no_hints():
    for said in ("roti canai satu teh tarik satu", "nasi goreng kampung tak nak pedas dengan teh ais kurang manis",
                 "maggi goreng satu tak nak taugeh telur asing", "semua bungkus ya", "tu je",
                 "mee goreng basah telur mata", "berapa harga roti canai"):
        assert hearing.hints(said) == [], said


def test_a_note_that_names_an_item_is_spotted():
    assert hearing.item_like("lima ais", "barli panas") == "limau ais"
    for real_note in ("tak nak biji", "kuah banjir", "bawang sikit", "kurang manis", "satu garing, satu biasa", "itik goreng"):
        assert hearing.item_like(real_note, "barli panas") is None, real_note


# ── nothing asked for is lost ──

def test_dropped_request_is_written_on_the_item_it_followed():
    d = notes_guard.keep_requests(data([{"op": "add", "item": "nasi goreng kampung", "qty": 1, "notes": []},
                                        {"op": "add", "item": "teh ais", "qty": 1, "notes": []}]),
                                  "nasi goreng kampung tak nak pedas dengan teh ais kurang manis", [])
    assert d["ops"][0]["notes"] == ["tak nak pedas"] and d["ops"][1]["notes"] == ["kurang manis"]


def test_dropped_request_after_a_misheard_item_goes_to_that_item():
    d = notes_guard.keep_requests(data([{"op": "add", "item": "barli panas", "qty": 1, "notes": []},
                                        {"op": "add", "item": "limau ais", "qty": 1, "notes": []}]),
                                  "barli panas dengan lima ais tak nak biji", [])
    assert d["ops"][0]["notes"] == [] and d["ops"][1]["notes"] == ["tak nak biji"]


def test_count_is_kept_when_only_some_get_the_request():
    d = notes_guard.keep_requests(data([{"op": "add", "item": "teh ais", "qty": 2, "notes": []}]),
                                  "bagi saya dua teh ais, satu kurang manis, satu biasa", [])
    assert d["ops"][0]["notes"] == ["satu kurang manis"]


def test_request_with_no_item_goes_on_the_last_item_ordered():
    order = [{"name": "Roti Canai", "qty": 1, "modifiers": []}, {"name": "Teh Ais", "qty": 1, "modifiers": []}]
    d = notes_guard.keep_requests(data([], intent="other"), "kurang manis ya", order)
    assert d["ops"] == [{"op": "note", "item": "teh ais", "notes": ["kurang manis"]}] and d["intent"] == "order"


def test_nothing_is_added_when_it_was_already_written_or_is_not_a_request():
    full = [{"op": "add", "item": "teh tarik", "qty": 1, "notes": ["kurang manis"]}]
    assert notes_guard.keep_requests(data(full), "teh tarik satu kurang manis", [])["ops"] == full
    order = [{"name": "Teh Ais", "qty": 1, "modifiers": ["kurang manis"]}]
    for said, d in [
        ("tak nak minum", data([], answer_to_aisha="no")),                       # an answer to Aisha
        ("cancel teh ais yang kurang manis tu", data([{"op": "remove", "item": "teh ais"}])),
        ("nasi goreng kampung pedas tak", data([], intent="question")),
        ("tak nak roti canai tu", data([], intent="other")),                    # names an item: not a remark
        ("tambah teh ais satu", data([{"op": "set_qty", "item": "teh ais", "qty": 2}])),
        ("tak payah la", data([], intent="other")),
    ]:
        before = copy.deepcopy(d["ops"])
        assert notes_guard.keep_requests(d, said, order)["ops"] == before, said


def test_unmatched_keeps_only_real_foods_not_on_the_menu():
    assert notes_guard.real_unmatched(["senarai", "roti canai", "pizza", "itik goreng", "china"]) == ["pizza", "itik goreng"]


def test_chatter_is_not_written_as_a_request():
    order = [{"name": "Teh Ais", "qty": 2, "modifiers": []}]
    for said in ("lama tak nak siap", "tak nak tunggu lama", "kurang pasti la"):
        assert notes_guard.keep_requests(data([], intent="other"), said, order)["ops"] == [], said


def test_shorter_name_with_a_remark_means_the_item_already_ordered():
    import brain
    order = [{"name": "Roti Canai", "qty": 1, "modifiers": []}, {"name": "Roti Telur Bawang", "qty": 1, "modifiers": []}]
    d = brain.same_item_again(data([{"op": "add", "item": "roti bawang", "qty": 1, "notes": ["bawang sikit"]}]),
                              "roti bawang nak bawang sikit", order)
    assert d["ops"] == [{"op": "note", "item": "roti telur bawang", "notes": ["bawang sikit"]}]
    # with a number it really is a new item
    d = brain.same_item_again(data([{"op": "add", "item": "roti bawang", "qty": 1, "notes": ["bawang sikit"]}]),
                              "roti bawang satu, bawang sikit", order)
    assert d["ops"][0]["op"] == "add"


def test_misheard_item_in_a_note_becomes_its_own_item_with_what_followed_it():
    import brain
    d = brain.repair(data([{"op": "add", "item": "barli panas", "qty": 1, "notes": ["tak nak biji", "lima ais"]}]),
                     "saya nak barli panas dengan lima ais tak nak biji")
    assert d["ops"] == [{"op": "add", "item": "barli panas", "qty": 1, "notes": []},
                        {"op": "add", "item": "limau ais", "qty": 1, "notes": ["tak nak biji"]}]


def test_same_words_in_another_order_point_to_the_menu_item():
    assert hearing.hints("teh o ais limau satu") == [("teh o ais limau", "teh o limau ais")]
    assert hearing.hints("ais milo dua") == [("ais milo", "milo ais")]
    assert hearing.hints("tarik teh dua") == [("tarik teh", "teh tarik")]
    # two real items said one after the other are left alone
    for said in ("milo ais teh", "teh ais limau panas", "limau ais teh o ais", "teh ais lima"):
        assert hearing.hints(said) == [], said


def test_a_side_request_is_a_note_not_a_missing_menu_item():
    d = data([{"op": "add", "item": "roti canai", "qty": 3, "notes": []},
              {"op": "add", "item": "teh o ais", "qty": 2, "notes": []}], unmatched=["kuah kari campur dal"])
    out = notes_guard.sides_are_notes(d, "roti canai tiga, kuah kari campur dal, dengan teh o ais dua", [])
    assert out["unmatched"] == []
    assert out["ops"][0]["notes"] == ["kuah kari campur dal"] and out["ops"][1]["notes"] == []
    # a real dish that is not on the menu still gets "tak ada dalam menu"
    d = data([{"op": "add", "item": "mee goreng mamak", "qty": 1, "notes": []}], unmatched=["ayam masak lemak"])
    assert notes_guard.sides_are_notes(d, "mee goreng mamak satu dengan ayam masak lemak", [])["unmatched"] == ["ayam masak lemak"]
    # said alone, it goes on the last item ordered
    d = data([], unmatched=["sambal lebih"])
    out = notes_guard.sides_are_notes(d, "sambal lebih", [{"name": "Nasi Lemak", "qty": 1, "price": 3.0, "modifiers": []}])
    assert out["ops"] == [{"op": "note", "item": "nasi lemak", "notes": ["sambal lebih"]}] and out["unmatched"] == []


def test_the_customers_exact_words_beat_the_ai_s_item_choice():
    import brain

    def fix(speech, ops, alts=None):
        out = brain.exact_names_win(data(ops), speech, alts)
        return [o.get("with") or o.get("item") for o in out["ops"]]

    add = lambda name, **kw: dict({"op": "add", "item": name, "qty": 1, "notes": []}, **kw)
    # the AI swapped or dropped one word of a name that was said word for word
    assert fix("saya nak teh c ais satu", [add("kopi c ais")]) == ["teh c ais"]
    assert fix("nasi goreng kampung satu", [add("nasi goreng cina")]) == ["nasi goreng kampung"]
    assert fix("kopi o ais satu", [add("kopi ais")]) == ["kopi o ais"]
    # a choice the words support is never touched
    assert fix("teh c ais dua kopi c ais satu", [add("teh c ais", qty=2), add("kopi c ais")]) == ["teh c ais", "kopi c ais"]
    assert fix("saya nak barli panas dengan lima ais tak nak biji", [add("barli panas"), add("limau ais")]) == ["barli panas", "limau ais"]
    assert fix("roti canai telur satu", [add("roti telur")]) == ["roti telur"]
    assert fix("teh o ais limau satu", [add("teh o limau ais")]) == ["teh o limau ais"]
    assert fix("teh ais besar satu", [add("teh ais jumbo")]) == ["teh ais jumbo"]
    assert fix("milo ais, eh bukan, teh ais", [add("teh ais")]) == ["teh ais"]
    assert fix("teh tarik tu buat ais", [{"op": "replace", "item": "teh tarik", "with": "teh ais"}]) == ["teh ais"]
    assert fix("kopi c ais satu", [add("teh c ais")], [{"text": "teh c ais satu"}]) == ["teh c ais"]   # another hearing said it


def test_a_dish_that_is_not_on_the_menu_is_never_swapped_for_a_lookalike():
    import brain
    for name in ("ayam masak lemak", "ikan bakar", "roti john", "nasi ayam penyet", "sup tulang", "char kuey teow", "pizza"):
        assert brain._key(name) is None, name
    out = brain.check(data([{"op": "add", "item": "mee goreng mamak", "qty": 1, "notes": []},
                            {"op": "add", "item": "ayam masak lemak", "qty": 1, "notes": []}]),
                      "mee goreng mamak satu dengan ayam masak lemak", [], [])
    assert [o["item"] for o in out["ops"]] == ["mee goreng mamak"] and out["unmatched"] == ["ayam masak lemak"]


def test_names_the_ai_spells_differently_still_find_their_menu_item():
    import brain
    assert all(brain._resolve(k) == (k, None) for k in brain.MENU)
    assert brain._resolve("roti chanai") == ("roti canai", None)
    assert brain._resolve("teh o ais limau") == ("teh o limau ais", None)
    assert brain._resolve("kuetiau goreng") == ("kuey teow goreng", None)
    assert brain._resolve("Teh Ais") == ("teh ais", None)
    # extra words that only describe the item are kept as a note, not lost
    assert brain._resolve("teh c kosong") == ("teh c", "kosong")
    assert brain._resolve("roti canai (garing)") == ("roti canai", "garing")
    out = brain.check(data([{"op": "add", "item": "teh ais kurang manis", "qty": 2, "notes": []}]), "teh ais dua kurang manis", [], [])
    assert out["ops"] == [{"op": "add", "item": "teh ais", "qty": 2, "notes": ["kurang manis"]}]


def test_ais_said_after_a_drink_is_kept():
    import brain
    add = lambda name, **kw: dict({"op": "add", "item": name, "qty": 1, "notes": []}, **kw)
    run = lambda speech, ops: [(o["item"], o["notes"]) for o in brain.check(data(ops), speech, [], [])["ops"]]
    assert run("teh si kosong ais satu", [add("teh c")]) == [("teh c ais", ["kosong"])]
    assert run("kopi o kaw ais satu", [add("kopi o", notes=["kaw"])]) == [("kopi o ais", ["kaw"])]
    assert run("milo kurang manis ais dua", [add("milo", qty=2, notes=["kurang manis"])]) == [("milo ais", ["kurang manis"])]
    # remarks about ice, and ice that belongs to the next item, change nothing
    assert run("teh tarik tak nak ais", [add("teh tarik", notes=["tak nak ais"])]) == [("teh tarik", ["tak nak ais"])]
    assert run("teh o kurang ais", [add("teh o", notes=["kurang ais"])]) == [("teh o", ["kurang ais"])]
    assert run("teh c, ais kosong satu", [add("teh c"), add("ais kosong")]) == [("teh c", []), ("ais kosong", [])]
    assert run("roti canai satu teh ais satu", [add("roti canai"), add("teh ais")]) == [("roti canai", []), ("teh ais", [])]


def test_checks_found_with_the_backup_ai():
    import brain
    add = lambda name, **kw: dict({"op": "add", "item": name, "qty": 1, "notes": []}, **kw)
    line = lambda n: {"name": n.title(), "qty": 1, "price": 1.0, "modifiers": []}
    run = lambda speech, ops, order=(): brain.check(data(ops), speech, [], list(order))
    # a remark aimed at a shorter name goes on the item already ordered
    out = run("roti bawang nak bawang sikit", [{"op": "note", "item": "roti bawang", "notes": ["bawang sikit"]}],
              [line("roti canai"), line("roti telur bawang")])
    assert out["ops"] == [{"op": "note", "item": "roti telur bawang", "notes": ["bawang sikit"]}]
    # a name the AI made up falls back to the item that was said, with the customer's own request
    out = run("roti canai kuah dal asing", [add("roti canai kuah sardin", notes=["kuah asing"])])
    assert out["ops"][0]["item"] == "roti canai" and "kuah dal asing" in out["ops"][0]["notes"] and out["unmatched"] == []
    assert not any("sardin" in n for n in out["ops"][0]["notes"])
    # "ais" inside the name or a note picks the iced drink
    assert run("teh si kosong ais satu", [add("teh c kosong ais")])["ops"] == [add("teh c ais", notes=["kosong"])]
    assert run("teh si kosong ais satu", [add("teh c", notes=["kosong ais"])])["ops"] == [add("teh c ais", notes=["kosong"])]
    assert run("teh o kurang ais", [add("teh o kurang ais")])["ops"] == [add("teh o", notes=["kurang ais"])]
    # a cancelled item leaves the order even when the AI only added the new one
    out = run("eh tak jadi teh ais, bagi air suam je", [add("air suam")], [line("teh ais"), line("nasi goreng kampung")])
    assert out["ops"][0] == {"op": "remove", "item": "teh ais", "qty": None} and out["ops"][1]["item"] == "air suam"
    out = run("eh tak jadi teh ais, bagi air suam je", [{"op": "replace", "item": "teh ais", "with": "air suam"}], [line("teh ais")])
    assert [o["op"] for o in out["ops"]] == ["replace"]


def test_no_stand_in_for_a_dish_that_is_not_on_the_menu():
    import brain
    add = lambda name, **kw: dict({"op": "add", "item": name, "qty": 1, "notes": []}, **kw)
    out = brain.check(data([add("ikan goreng"), add("teh ais")], unmatched=["ikan bakar"]),
                      "ikan bakar satu dengan teh ais", [], [])
    assert [o["item"] for o in out["ops"]] == ["teh ais"] and out["unmatched"] == ["ikan bakar"]
    # items that were said, or heard as a sound-alike, stay even next to an unmatched dish
    out = brain.check(data([add("ikan goreng"), add("teh ais")], unmatched=["ikan bakar"]),
                      "ikan goreng satu, ikan bakar satu, teh ais", [], [])
    assert [o["item"] for o in out["ops"]] == ["ikan goreng", "teh ais"]
    out = brain.check(data([add("nasi ayam")], unmatched=["nasi ayam penyet"]), "nasi ayam penyet satu", [], [])
    assert out["ops"] == [] and out["unmatched"] == ["nasi ayam penyet"]
    out = brain.check(data([add("nasi ayam")], unmatched=["nasi ayam penyet"]), "nasi ayam satu, nasi ayam penyet satu", [], [])
    assert [o["item"] for o in out["ops"]] == ["nasi ayam"]
    out = brain.check(data([add("barli panas"), add("limau ais", notes=["tak nak biji"])], unmatched=["limau bali"]),
                      "saya nak barli panas dengan lima ais tak nak biji, limau bali", [], [])
    assert [o["item"] for o in out["ops"]] == ["barli panas", "limau ais"]
