"""The Exhibits screen, run without a browser, against the test database."""

import dataclasses
import html
import uuid
from datetime import datetime
from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from caselens import (answers, cases, config, custodychecks, exhibitdemo, exhibits, importer,
                      knowledge, ollama, scene)
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.generate import generate_case
from caselens.review import load_review

APP = str(Path(__file__).resolve().parent.parent / "app.py")


@pytest.fixture
def home(settings, tmp_path, monkeypatch):
    monkeypatch.setattr(config, "load_settings", lambda path=None: dataclasses.replace(
        settings, database=settings.test_database))
    monkeypatch.setattr(importer, "ANCHOR_DIR", tmp_path / "anchors")
    monkeypatch.setattr(cases, "DEMOS", tmp_path / "demo")
    monkeypatch.setattr(knowledge, "SOURCES", tmp_path / "sources")
    monkeypatch.setattr(knowledge, "KNOWLEDGE_LOG", f"test-{uuid.uuid4().hex}")
    monkeypatch.setattr(answers, "KEPT_ANSWERS", tmp_path / "kb")
    monkeypatch.setattr(scene, "SCENES", tmp_path / "scenes")
    monkeypatch.setattr(exhibits, "EXHIBITS", tmp_path / "exhibits")
    return AppTest.from_file(APP, default_timeout=60).run()


def shown(screen):
    return "\n".join([t.value.to_csv(index=False) for t in screen.dataframe] + [
        e.value for kind in (screen.text, screen.warning, screen.error, screen.info,
                             screen.success, screen.caption, screen.subheader,
                             screen.markdown)
        for e in kind] + [html.unescape(h.proto.body) for h in screen.get("html")
                          if not h.proto.body.startswith("<style")])


def open_exhibit(screen, place):
    """Press the button under the card in that place."""
    cards = [b for b in screen.button if (b.key or "").startswith("card_")]
    cards[place].click().run()
    assert not screen.exception
    return screen


def press(screen, key):
    screen.button(key=key).click().run()
    assert not screen.exception
    return screen


def widget(kind, name):
    """The widget "event_seal" has the key event_<exhibit>_<latest entry>_seal."""
    form, field = name.split("_", 1)
    return next(w for w in kind if (w.key or "").startswith(name) or (
        (w.key or "").startswith(f"{form}_") and w.key.endswith(f"_{field}")))


def new_case(screen):
    screen.text_input(key="new_id").set_value(f"test-{uuid.uuid4().hex}")
    return press(screen, "new_scene")


def register(screen, name, kind):
    screen.text_input(key="exhibit_by").set_value("Asha")
    widget(screen.text_input, "holder_name").set_value(name)
    widget(screen.radio, "holder_kind").set_value(kind)
    widget(screen.checkbox, "holder_simulated").check()
    return press(screen, "holder_add")


def add(screen, number="EX-1", simulated=True):
    for name, kind in (("Officer A", "person"), ("Driver D", "person"), ("Lab desk", "place")):
        register(screen, name, kind)
    widget(screen.text_input, "add_number").set_value(number)
    widget(screen.selectbox, "add_type").set_value("phone")
    for field, value in (("description", "Black *phone*"), ("place", "Hall table"),
                         ("packaging", "Bag"), ("seal", "S-1")):
        widget(screen.text_input, f"add_{field}").set_value(value)
    widget(screen.selectbox, "add_collected_by").set_value("Officer A")
    widget(screen.datetime_input, "add_at").set_value(datetime(2026, 12, 7, 10, 5))
    if simulated:
        widget(screen.checkbox, "add_simulated").check()
    return press(screen, "exhibit_add")


def test_the_demo_shows_clean_and_flagged_exhibits_labelled_simulated(home, monkeypatch):
    def off(*args, **kwargs):
        raise AssertionError("the demo asked for the model")

    monkeypatch.setattr(ollama, "Ollama", off)
    press(home, "load_exhibit_demo")
    assert not home.error and home.warning[0].value.startswith("SIMULATED DATA")
    text = shown(home)
    assert "EX-1" in text and "blood swab" in text and "tool mark" in text
    assert "No flags" in text and "corrected by entry" in text  # the phone is shown first
    assert "3 flags" in text and "5 flags" in text  # on the other cards
    assert "Carried by Driver D" in text and "within the limit of 2 h" in text
    assert "No evidence imported" in text and "Checks failed" not in text
    metrics = {m.label: m.value for m in home.metric}
    assert int(metrics["Exhibit flags"]) >= 6
    cards = [b.label for b in home.button if (b.key or "").startswith("card_")]
    open_exhibit(home, 1)
    assert custodychecks.HOLDER in shown(home) and "3 h 15 min" in shown(home)
    assert custodychecks.TRANSIT in shown(home)
    assert custodychecks.LATE in shown(home) and "The limit set for this exhibit is 24 h" in shown(home)
    open_exhibit(home, 2)
    text = shown(home)
    assert len(cards) == 8 and not home.exception
    for kind in (custodychecks.SEAL, custodychecks.RECEIPT, custodychecks.ORDER):
        assert kind in text
    assert "not checked" in text and "tampering" not in text.lower()


def test_the_demo_covers_every_check_and_one_exhibit_is_clean(app_db, settings, home):
    conn = connect(settings, settings.test_database)
    try:
        case_id = exhibitdemo.load_exhibit_demo(app_db, conn)
        review = load_review(app_db, CustodyLog(conn, case_id, importer.ANCHOR_DIR), "")
    finally:
        conn.close()
    flags = [custodychecks.check(e) for e in review.exhibits.exhibits]
    assert [len(f) for f in flags] == [0, 3, 5, 2, 0, 0, 0, 0]
    assert [e.dna for e in review.exhibits.exhibits] == [False, True, False, True] + [False] * 4
    assert custodychecks.DNA_LATE not in {f.kind for f in flags[1]}  # 46 h 50 min
    assert [f.kind for f in flags[3]] == [custodychecks.DNA_LATE, custodychecks.HELD_OPEN]
    assert cases.unconfirmed(review) == (5, 9)
    assert {f.kind for found in flags for f in found} == set(
        custodychecks.CHECKS) - {custodychecks.UNTIMED}


def test_an_exhibit_is_added_and_an_event_recorded_flagged_and_corrected(home):
    new_case(home)
    assert "No evidence imported" in shown(home) and "No exhibits yet" in shown(home)
    add(home)
    assert not home.error and "EXHIBIT_ADD" in shown(home) and "Black *phone*" in shown(home)
    assert home.warning[0].value.startswith("SIMULATED DATA")
    kind = widget(home.selectbox, "event_kind")
    assert kind.value is None  # nothing is chosen for the user
    kind.set_value("seal checked").run()
    widget(home.datetime_input, "event_at").set_value(datetime(2026, 12, 7, 11, 0))
    widget(home.selectbox, "event_giver").set_value("Officer A")
    widget(home.text_input, "event_seal").set_value("S-2")
    press(home, "exhibit_record")
    text = shown(home)
    assert not home.error and custodychecks.SEAL in text and "What to do" in text
    assert "2026-12-07 11:00" in text
    assert widget(home.selectbox, "event_kind").value is None  # empty for the next one
    home.selectbox(key="correct_which").select_index(1).run()
    assert widget(home.selectbox, "fix_giver").value == "Officer A"
    widget(home.text_input, "fix_seal").set_value("S-1")
    press(home, "exhibit_correct")
    assert "Not recorded" in shown(home) and "Why this is corrected" in shown(home)
    widget(home.text_input, "correct_why").set_value("Misread")
    press(home, "exhibit_correct")
    assert "No flags" in shown(home) and "corrected by entry" in shown(home)
    assert "Misread" in shown(home) and shown(home).count("EXHIBIT_EVENT") == 2


def test_the_time_must_be_given_or_said_to_be_unknown(home):
    add(new_case(home))
    widget(home.selectbox, "event_kind").set_value("seal checked").run()
    widget(home.selectbox, "event_giver").set_value("Officer A")
    widget(home.text_input, "event_seal").set_value("S-1")
    press(home, "exhibit_record")
    assert "not known" in shown(home) and "EXHIBIT_EVENT" not in shown(home)
    widget(home.checkbox, "event_unknown").check()
    press(home, "exhibit_record")
    assert custodychecks.UNTIMED in shown(home) and "EXHIBIT_EVENT" in shown(home)


def test_a_lab_limit_is_never_filled_in_or_suggested(home):
    add(new_case(home))
    assert widget(home.number_input, "limit_hours").value is None
    assert "No lab limit is set" in shown(home)
    widget(home.number_input, "limit_hours").set_value(24.0)
    widget(home.text_input, "limit_reason").set_value("Agreed")
    press(home, "exhibit_limit")
    assert "Lab limit: 24 h" in shown(home) and "EXHIBIT_LIMIT" in shown(home)


def record_trip(screen, carrier):
    """Officer A to the lab, 11:00 to 13:30."""
    for kind, hour, minute in (("handed over", 11, 0), ("received", 13, 30)):
        widget(screen.selectbox, "event_kind").set_value(kind).run()
        widget(screen.datetime_input, "event_at").set_value(datetime(2026, 12, 7, hour, minute))
        widget(screen.selectbox, "event_giver").set_value("Officer A")
        widget(screen.selectbox, "event_receiver").set_value("Lab desk")
        widget(screen.text_input, "event_seal").set_value("S-1")
        if kind == "handed over":
            box = widget(screen.selectbox, "event_carrier")
            assert box.value == "" and "Lab desk" not in box.options
            box.set_value(carrier)
        press(screen, "exhibit_record")
        assert not screen.error


def test_transit_with_a_carrier_is_shown_and_flagged_only_against_a_set_limit(home):
    add(new_case(home))
    record_trip(home, "Driver D")
    text = shown(home)
    assert "No flags" in text and "2 h 30 min" in text and "No transit limit is set" in text
    home.radio(key="limit_of").set_value("transit").run()
    assert widget(home.number_input, "limit_hours").value is None
    widget(home.number_input, "limit_hours").set_value(2.0)
    widget(home.text_input, "limit_reason").set_value("Agreed")
    press(home, "exhibit_limit")
    assert custodychecks.TRANSIT in shown(home) and "No lab limit is set" in shown(home)


def test_a_trip_without_a_carrier_is_flagged(home):
    add(new_case(home))
    record_trip(home, "")
    assert custodychecks.HOLDER in shown(home)


def test_an_explanation_is_recorded_and_the_flag_stays(home):
    add(new_case(home))
    record_trip(home, "")
    assert "Explanation recorded" not in shown(home)
    press(home, "explain_open_0")
    widget(home.text_area, "explain_text").set_value("In the *locked* car")
    press(home, "explain_0")
    text = shown(home)
    assert not home.error and custodychecks.HOLDER in text and "Explanation recorded" in text
    history = next(t.value for t in home.dataframe if "carrier" in t.value.columns)
    assert not history.isna().any().any()  # no "None" in the explanation's row
    assert "In the *locked* car" in text and "not checked" in text
    assert "EXHIBIT_EXPLAIN" in text and "Explanation by Asha" in text
    assert {m.label: m.value for m in home.metric}["Exhibit flags"] == "1"
    press(home, "explain_open_0")
    assert widget(home.text_area, "explain_text").value == ""  # empty for another one


def test_the_demo_has_flags_with_and_without_an_explanation(home):
    press(home, "load_exhibit_demo")
    open_exhibit(home, 1)
    flags = [h.proto.body for h in home.get("html") if 'class="cl-flag' in h.proto.body]
    assert sum("Explanation recorded" in f for f in flags) == 1 < len(flags)
    assert sum("cl-open" in f for f in flags) == len(flags) - 1
    assert "Made-up explanation" in shown(home)


def test_names_are_picked_from_the_register_which_starts_empty(home):
    new_case(home)
    assert "exhibit_add" not in [b.key for b in home.button]  # nobody to pick yet
    assert "Register" in shown(home)
    register(home, "Officer A", "person")
    assert "exhibit_add" in [b.key for b in home.button]
    assert widget(home.selectbox, "add_collected_by").options == ["Officer A"]
    assert widget(home.selectbox, "add_collected_by").value is None
    assert "EXHIBIT_HOLDER" in shown(home)
    register(home, "officer a", "place")
    assert "already registered" in shown(home)


def test_an_exhibit_that_is_not_confirmed_as_simulated_is_refused(home):
    add(new_case(home), simulated=False)
    assert "Tick this" in beside(home, "add_0_simulated") and "EXHIBIT_ADD" not in shown(home)


def test_a_changed_file_withholds_the_exhibits_and_their_flags(home, tmp_path):
    press(home, "load_exhibit_demo")
    next((tmp_path / "exhibits").rglob("*.json")).write_bytes(b"{}")
    home.run()
    text = shown(home)
    assert not home.exception and "Checks failed" in text
    assert "S-1001" not in text
    assert custodychecks.HOLDER not in text
    for drawing in ("cl-card", "cl-chain", "cl-flag"):  # nothing of an exhibit is drawn
        assert f'class="{drawing}' not in text
    assert {m.label: m.value for m in home.metric}["Exhibit flags"] == "Withheld"
    assert "exhibit_add" not in [b.key for b in home.button]


def test_exhibits_and_imported_evidence_share_a_case(home, tmp_path):
    add(new_case(home))
    generate_case(tmp_path / "case", seed=1)
    home.text_input(key="case_dir").set_value(str(tmp_path / "case"))
    press(home, "import")
    text = shown(home)
    assert not home.error and "HARD  subject P1" in text and "Black *phone*" in text
    assert "does not include exhibits" not in text


def test_a_mistyped_name_is_replaced_on_the_screen_and_the_history_shows_both(home):
    screen = add(new_case(home))
    widget(screen.selectbox, "retire_name").set_value("Officer A").run()
    widget(screen.text_input, "retire_replacement").set_value("Officer Ay")
    widget(screen.text_input, "retire_why").set_value("Typing slip")
    widget(screen.checkbox, "retire_simulated").check()
    text = shown(press(screen, "holder_retire"))
    assert "Officer A (now Officer Ay)" in text
    assert "Typing slip" in text
    assert "Officer A" not in widget(screen.selectbox, "retire_name").options


def test_a_name_in_use_is_not_retired_on_the_screen_without_a_replacement(home):
    screen = add(new_case(home))
    widget(screen.selectbox, "retire_name").set_value("Officer A").run()
    widget(screen.text_input, "retire_why").set_value("Typing slip")
    text = shown(press(screen, "holder_retire"))
    assert "Not retired" in text and "is used in entry" in text


# Fields, errors and confirmations

def beside(screen, key):
    """The message drawn directly under the widget whose key starts like this."""
    def walk(block):
        for child in block.children.values():
            if hasattr(child, "children"):
                yield from walk(child)
            else:
                yield child
    last = None
    for element in walk(screen.main):
        if element.type == "html" and "cl-error" in element.proto.body and last and (
                last.startswith(key)):
            return html.unescape(element.proto.body)
        last = getattr(element, "key", None) or last
    return ""


def test_missing_fields_are_marked_and_named_beside_the_field(home):
    add(new_case(home))
    before = shown(home).count("EXHIBIT_ADD")
    press(home, "exhibit_add")
    assert "Fill in" in beside(home, "add_1_number")
    assert "Give a date and time" in beside(home, "add_1_at")
    assert "Fill in" in beside(home, "add_1_place")
    assert beside(home, "add_1_seal") == ""  # it may be left empty
    text = shown(home)
    assert "Not added" in text and "Exhibit number" in text and text.count("EXHIBIT_ADD") == before
    labels = {w.key.rsplit("_", 1)[-1]: w.label for w in home.text_input
              if w.key.startswith("add_1_")}
    assert labels["number"].endswith("*") and not labels["seal"].endswith("*")


def test_messages_do_not_move_what_is_below_them(home):
    """If they did, the browser would close the open form and hide its errors."""
    add(new_case(home))
    home.run()

    def places():
        def walk(block, path=()):
            for place, child in block.children.items():
                if hasattr(child, "children"):
                    if child.type == "expander":
                        yield child.label, (*path, place)
                    yield from walk(child, (*path, place))
        return dict(walk(home.main))
    before = places()
    home.text_input(key="exhibit_by").set_value("")
    press(home, "exhibit_add")
    assert beside(home, "exhibit_by") and beside(home, "add_1_number")
    assert places() == before


def test_an_error_goes_away_once_its_field_is_filled_in(home):
    add(new_case(home))
    press(home, "exhibit_add")
    home.text_input(key="add_1_number").set_value("EX-2").run()
    assert beside(home, "add_1_number") == "" and beside(home, "add_1_place")


def test_a_refusal_is_shown_beside_the_field_it_is_about(home):
    add(new_case(home))
    for field, value in (("number", "ex-1"), ("description", "d"), ("place", "p"),
                         ("packaging", "b")):
        home.text_input(key=f"add_1_{field}").set_value(value)
    home.selectbox(key="add_1_type").set_value("phone")
    home.selectbox(key="add_1_collected_by").set_value("Officer A")
    home.datetime_input(key="add_1_at").set_value(datetime(2026, 12, 7, 10, 5))
    home.checkbox(key="add_1_simulated").check()
    press(home, "exhibit_add")
    assert "already used" in beside(home, "add_1_number")


def test_your_name_is_asked_for_beside_its_field(home):
    add(new_case(home))
    home.text_input(key="exhibit_by").set_value("")
    widget(home.selectbox, "event_kind").set_value("seal checked").run()
    press(home, "exhibit_record")
    assert "Fill in" in beside(home, "exhibit_by")
    assert "Your name" in shown(home)


def test_a_saved_entry_is_confirmed_with_its_number(home):
    add(new_case(home))
    confirmed = [s.value for s in home.success]
    assert any("Exhibit added" in s and "entry 4" in s for s in confirmed)
    home.run()
    assert not home.success  # said once


def test_a_new_exhibit_is_opened_after_it_is_added(home):
    add(add(new_case(home)), "EX-2")
    opened = [b for b in home.button if (b.key or "").startswith("card_") and b.disabled]
    assert len(opened) == 1 and "EX" in opened[0].label
    assert opened[0].key == [b.key for b in home.button if (b.key or "").startswith("card_")][1]


def test_a_typed_number_is_not_read_as_formatting_on_a_button(home):
    add(new_case(home), "**X** :red[a]")
    label, = [b.label for b in home.button if (b.key or "").startswith("card_")]
    assert "\\*\\*X" in label and ":red[" not in label


def test_hashes_are_only_under_details(home):
    press(home, "load_exhibit_demo")
    table = next(t.value for t in home.dataframe if "carrier" in t.value.columns)
    assert {"file SHA-256", "entry SHA-256"} <= set(table.columns)
    assert all(len(v) == 64 for v in table["entry SHA-256"])
    holding = [e for e in home.expander if any("carrier" in d.value.columns for d in e.dataframe)]
    assert [e.label.startswith("Details") for e in holding] == [True]
