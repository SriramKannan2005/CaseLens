"""Opening or resealing an exhibit that is held pending trial or appeal."""

from datetime import datetime

import pytest

from caselens import custodychecks as cc
from caselens import exhibitview
from caselens.exhibits import (HANDED_OVER, HELD, MISTAKE, OPENED, RECEIVED, RESEALED,
                               SEAL_CHECKED)
from test_court_rules import INDIA, exhibit, kinds, notes, to_lab
from test_confirmations import build, unprinted  # noqa: F401
from test_custodychecks import A, LAB
from test_exhibits import (book, folders, log, only, record)  # noqa: F401
from test_exhibits_app import home, new_case, press, shown, widget  # noqa: F401
from test_exhibits_app import add as add_on_screen

HOLD = (10, HELD, LAB, "", "S2")
EXAMINED = [*to_lab(1), (2, OPENED, LAB, "", "S1"), (3, RESEALED, LAB, "", "S2")]


def permitted(hours, kind, seal, reference="Order 5"):
    return (hours, kind, LAB, "", seal, {"permission": reference})


def test_lab_examination_before_the_mark_is_never_flagged():
    assert kinds(exhibit(*EXAMINED)) == [] and kinds(exhibit(*EXAMINED, HOLD)) == []


def test_each_opening_and_resealing_after_the_mark_needs_a_reference():
    made = exhibit(*EXAMINED, HOLD, (11, OPENED, LAB, "", "S2"), (12, RESEALED, LAB, "", "S3"))
    assert [(f.kind, f.events) for f in cc.check(made)] == [
        (cc.HELD_OPEN, (6, 7)), (cc.HELD_OPEN, (6, 8))]
    made = exhibit(*EXAMINED, HOLD, permitted(11, OPENED, "S2"), (12, RESEALED, LAB, "", "S3"))
    assert [f.events for f in cc.check(made)] == [(6, 8)]
    made = exhibit(*EXAMINED, HOLD, permitted(11, OPENED, "S2"), permitted(12, RESEALED, "S3"))
    assert kinds(made) == []


def test_nothing_but_opening_and_resealing_is_flagged_after_the_mark():
    assert kinds(exhibit(*EXAMINED, HOLD, (11, SEAL_CHECKED, LAB, "", "S2"),
                         (12, HANDED_OVER, LAB, A, "S2"), (12, RECEIVED, LAB, A, "S2"))) == []


def test_a_package_opened_before_the_mark_and_resealed_after_it_is_flagged():
    made = exhibit(*to_lab(1), (2, OPENED, LAB, "", "S1"), (3, HELD, LAB, "", ""),
                   (4, RESEALED, LAB, "", "S2"))
    assert [f.events for f in cc.check(made)] == [(5, 6)]


def test_the_recorded_time_decides_and_not_the_order_of_entry():
    late_entry = exhibit(*to_lab(1), HOLD, (2, OPENED, LAB, "", "S1"), (3, RESEALED, LAB, "", "S2"))
    assert kinds(late_entry) == []  # done before the mark, entered after it


def test_an_unknown_time_goes_by_the_order_of_entry():
    made = exhibit(*EXAMINED, HOLD, (None, OPENED, LAB, "", "S2"))
    assert kinds(made) == [cc.HELD_OPEN, cc.UNTIMED]


def test_the_held_mark_counts_only_on_an_exhibit_marked_for_dna():
    made = exhibit(*EXAMINED, HOLD, (11, OPENED, LAB, "", "S2"), dna=False)
    assert kinds(made) == []


@pytest.mark.parametrize("day, covered", [(14, False), (15, True)])
def test_a_held_sample_from_before_the_judgment_is_not_flagged(day, covered):
    made = exhibit(*EXAMINED, HOLD, (11, OPENED, LAB, "", "S2"),
                   collected=datetime(2025, 7, day, 9, 0, tzinfo=INDIA))
    assert (cc.HELD_OPEN in kinds(made)) is covered
    assert ("Collected before 15 July 2025" in notes(made)) is not covered


def test_the_held_flag_asks_for_a_reference_and_blames_nobody():
    flag, = cc.check(exhibit(*EXAMINED, HOLD, (11, OPENED, LAB, "", "S2")))
    assert "no court permission reference" in flag.text and "2025 INSC 845" in flag.text
    assert "direction 3" in flag.text and flag.ask.endswith("?")


def test_the_notes_say_whether_it_is_held_and_what_is_not_checked():
    assert "Not marked as held" in notes(exhibit())
    assert "Held pending trial or appeal" in notes(exhibit(*EXAMINED, HOLD))
    assert "does not check the permission" in notes(exhibit(*EXAMINED, HOLD))


def test_the_held_mark_is_refused_without_the_dna_mark(book):  # noqa: F811
    with pytest.raises(ValueError, match="marked for DNA examination"):
        record(book, HELD)


@pytest.fixture
def held(book):  # noqa: F811
    book.mark_dna(only(book).id, True, "Asked by the lab", "Asha", only(book).seen)
    record(book, HELD, at="2026-12-08 09:00")
    return book


def test_the_reference_is_kept_with_the_entry_and_can_be_added_by_a_correction(
        held, build):  # noqa: F811
    record(held, OPENED, at="2026-12-08 10:00", reason="Second test")
    assert kinds(only(held)) == [cc.HELD_OPEN]
    wrong = only(held).events[-1].sequence
    record(held, OPENED, at="2026-12-08 10:00", reason="Second test", permission="Order 5",
           corrects=wrong, why="The reference was left out")
    assert only(held).events[-1].permission == "Order 5" and kinds(only(held)) == []
    _, page = build()
    assert "Court permission reference: Order 5" in page.text
    assert "Order 5" in exhibitview.chain_html(only(held))


def test_a_reference_belongs_only_to_opening_and_resealing(held):
    with pytest.raises(ValueError, match="court permission reference"):
        record(held, SEAL_CHECKED, at="2026-12-08 10:00", permission="Order 5")


def test_a_mistaken_held_mark_is_corrected_like_any_event(held):
    with pytest.raises(ValueError, match="correct entry"):
        held.mark_dna(only(held).id, False, "x", "Asha", only(held).seen)
    mark = only(held).events[-1].sequence
    record(held, MISTAKE, corrects=mark, why="Wrong exhibit")
    assert not only(held).held and len(only(held).events) == 3
    held.mark_dna(only(held).id, False, "Wrong exhibit", "Asha", only(held).seen)


def test_the_screen_offers_the_held_mark_only_after_the_dna_mark(home):  # noqa: F811
    add_on_screen(new_case(home))
    assert HELD not in widget(home.selectbox, "event_kind").options
    widget(home.text_input, "mark_reason").set_value("Asked by the lab")
    press(home, "exhibit_mark")
    assert HELD in widget(home.selectbox, "event_kind").options

    def fill(kind, hour, **typed):
        widget(home.selectbox, "event_kind").set_value(kind).run()
        asked = [w.key for w in home.text_input if w.key.endswith("_permission")]
        widget(home.datetime_input, "event_at").set_value(datetime(2026, 12, 8, hour, 0))
        widget(home.selectbox, "event_giver").set_value("Officer A")
        for field, value in {"seal": "S-1", **typed}.items():
            widget(home.text_input, f"event_{field}").set_value(value)
        press(home, "exhibit_record")
        assert not home.error
        return bool(asked)

    assert not fill(HELD, 9)
    assert fill(OPENED, 10, reason="Second test")
    assert cc.HELD_OPEN in shown(home)
    assert fill(RESEALED, 11, permission="Order 5")
    text = shown(home)
    assert "Order 5" in text and "does not check the permission" in text
