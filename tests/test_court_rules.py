"""The two checks taken from court directions, 2025 INSC 845, paragraph 44."""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from caselens import custodychecks as cc
from caselens import cases, caseview, exhibitview, homeview
from caselens.exhibits import HANDED_OVER, RECEIVED, SEAL_CHECKED, Mark
from test_confirmations import build, unprinted  # noqa: F401
from test_custodychecks import A, LAB, START
from test_custodychecks import exhibit as plain_exhibit
from test_exhibits import (add, book, folders, log, only, record, register)  # noqa: F401
from test_exhibits_app import home, new_case, press, shown, widget  # noqa: F401
from test_exhibits_app import add as add_on_screen
from test_overview import review as overview_review


def exhibit(*steps, dna=True, collected=START, type="blood swab", **options):
    made = plain_exhibit(*steps, **options)
    made.details["type"] = type
    shift = None if collected is None else collected - START
    for e in made.events:
        object.__setattr__(e, "at", None if shift is None and e.kind == "collected"
                           else e.at and e.at + (shift or timedelta(0)))
    if dna:
        made.marks.append(Mark(90, True, "Asked by the lab", "Asha", START))
    return made


def to_lab(hours, **more):
    return [(hours, HANDED_OVER, A, LAB, "S1"), (hours, RECEIVED, A, LAB, "S1", {"at_lab": True, **more})]


def kinds(made):
    return [f.kind for f in cc.check(made)]


def notes(made):
    return " ".join(cc.court_notes(made))


# 48 hours to the FSL

@pytest.mark.parametrize("hours, flagged", [(1, False), (48, False), (48 + 1 / 60, True), (90, True)])
def test_more_than_48_hours_to_the_fsl_is_flagged(hours, flagged):
    made = exhibit(*to_lab(hours))
    assert kinds(made) == ([cc.DNA_LATE] if flagged else [])
    assert ("within 48 hours" in notes(made)) is not flagged


def test_the_flag_names_its_entries_its_source_and_asks_for_the_case_diary_reference():
    flag, = cc.check(exhibit(*to_lab(50)))
    assert flag.events == (1, 3) and "2 d 2 h" in flag.text and "FSL" in flag.text
    assert "2025 INSC 845" in flag.text and "paragraph 44" in flag.text
    assert "case diary" in flag.ask and "reference" in flag.ask


@pytest.mark.parametrize("type", ["phone", "blood swab", "tool mark", "other"])
def test_an_exhibit_that_is_not_marked_is_never_checked(type):
    assert kinds(exhibit(*to_lab(90), dna=False, type=type)) == []


def test_an_unmarked_blood_swab_says_that_the_check_is_not_run():
    assert "not marked" in notes(exhibit(dna=False)) and "48-hour" in notes(exhibit(dna=False))
    assert notes(exhibit(dna=False, type="phone")) == ""


def test_a_mark_can_be_taken_back_and_set_again():
    made = exhibit(*to_lab(90))
    made.marks.append(Mark(91, False, "Wrong exhibit", "Asha", START))
    assert not made.dna and kinds(made) == []
    made.marks.append(Mark(92, True, "Right after all", "Asha", START))
    assert made.dna and kinds(made) == [cc.DNA_LATE]


def test_your_own_lab_limit_stays_a_separate_check():
    assert kinds(exhibit(*to_lab(50), limit=24)) == [cc.LATE, cc.DNA_LATE]
    assert kinds(exhibit(*to_lab(50), limit=72)) == [cc.DNA_LATE]


def test_what_cannot_be_checked_says_so_and_is_not_flagged_as_late():
    assert "No arrival at the FSL is recorded" in notes(exhibit())
    for made in (exhibit(*to_lab(50)[:1], (None, RECEIVED, A, LAB, "S1", {"at_lab": True})),
                 exhibit(*to_lab(50), collected=None),
                 exhibit((-1, HANDED_OVER, A, LAB, "S1"),
                         (-1, RECEIVED, A, LAB, "S1", {"at_lab": True}))):
        assert cc.DNA_LATE not in kinds(made) and "cannot be checked" in notes(made)
        assert "within" not in notes(made)


INDIA = timezone(timedelta(hours=5, minutes=30))


@pytest.mark.parametrize("collected, covered", [
    (datetime(2025, 7, 14, 23, 59, tzinfo=INDIA), False),
    (datetime(2025, 7, 15, 0, 0, tzinfo=INDIA), True)])
def test_a_sample_from_before_the_judgment_is_not_flagged_and_says_why(collected, covered):
    made = exhibit(*to_lab(90), collected=collected)
    assert (cc.DNA_LATE in kinds(made)) is covered
    assert ("Collected before 15 July 2025, the date of the judgment" in notes(made)) is not covered


def test_a_mark_is_a_new_entry_with_a_reason(book, log):  # noqa: F811
    exhibit_id = only(book).id
    with pytest.raises(ValueError, match="why it is marked"):
        book.mark_dna(exhibit_id, True, "", "Asha", only(book).seen)
    book.mark_dna(exhibit_id, True, "Asked by the lab", "Asha", only(book).seen)
    assert only(book).dna and log.entries()[-1].action == "EXHIBIT_MARK"
    with pytest.raises(ValueError, match="already"):
        book.mark_dna(exhibit_id, True, "Again", "Asha", only(book).seen)
    book.mark_dna(exhibit_id, False, "Wrong exhibit", "Asha", only(book).seen)
    assert not only(book).dna and [m.on for m in only(book).marks] == [True, False]


@pytest.fixture
def late(book):  # noqa: F811
    record(book, HANDED_OVER, at="2026-12-10 11:00", receiver="Lab desk")
    record(book, RECEIVED, at="2026-12-10 11:00", receiver="Lab desk", at_lab=True)
    book.mark_dna(only(book).id, True, "Asked by the lab", "Asha", only(book).seen)
    return book


def explain(book, diary=""):  # noqa: F811
    exhibit = only(book)
    flag, = cc.check(exhibit)
    book.explain(exhibit.id, flag, "The road was closed", "Asha", exhibit.seen, diary)
    return flag


def test_a_typed_explanation_is_not_the_case_diary(late):
    flag = explain(late)
    page = exhibitview.flag_html(only(late), flag, 1)
    assert cc.check(only(late)) == [flag]  # it stays
    assert "Case diary reference" in page and "not recorded" in page
    assert "A typed explanation here is not the case diary" in page


def test_the_case_diary_reference_is_kept_and_the_flag_stays(late, build):  # noqa: F811
    flag = explain(late, "CD 12, page 3")
    assert cc.check(only(late)) == [flag]
    page = exhibitview.flag_html(only(late), flag, 1)
    assert "CD 12, page 3" in page and "Explanation recorded" in page
    assert "Case diary reference: not recorded" not in page
    _, printed = build()
    assert "Case diary reference: CD 12, page 3" in printed.text
    assert "is not the case diary" in printed.text
    assert "Marked for DNA examination" in printed.text and "Asked by the lab" in printed.text


def test_only_the_48_hour_flag_takes_a_case_diary_reference(book):  # noqa: F811
    record(book, SEAL_CHECKED, seal="S-9")
    with pytest.raises(ValueError, match="case diary reference"):
        explain(book, "CD 12")


def test_the_mark_is_set_on_the_screen_and_nothing_is_marked_by_default(home):  # noqa: F811
    add_on_screen(new_case(home))
    assert "EXHIBIT_MARK" not in shown(home) and "Marked for DNA" not in shown(home)
    press(home, "exhibit_mark")
    assert "Not recorded" in shown(home) and "EXHIBIT_MARK" not in shown(home)
    widget(home.text_input, "mark_reason").set_value("Asked by the lab")
    press(home, "exhibit_mark")
    text = shown(home)
    assert not home.error and "EXHIBIT_MARK" in text and "Marked for DNA examination" in text
    assert "No arrival at the FSL is recorded" in text
    assert "not a check of legal compliance" in text


def test_the_screen_asks_for_the_diary_reference_on_that_flag(home):  # noqa: F811
    add_on_screen(new_case(home))
    widget(home.text_input, "mark_reason").set_value("Asked by the lab")
    press(home, "exhibit_mark")
    for kind in (HANDED_OVER, RECEIVED):
        widget(home.selectbox, "event_kind").set_value(kind).run()
        widget(home.datetime_input, "event_at").set_value(datetime(2026, 12, 10, 11, 0))
        widget(home.selectbox, "event_giver").set_value("Officer A")
        widget(home.selectbox, "event_receiver").set_value("Lab desk")
        widget(home.text_input, "event_seal").set_value("S-1")
        if kind == RECEIVED:
            box = widget(home.checkbox, "event_lab")
            assert "FSL" in box.label
            box.check()
        press(home, "exhibit_record")
    assert cc.DNA_LATE in shown(home)
    press(home, "explain_open_0")
    assert "is not the case diary" in shown(home)
    widget(home.text_area, "explain_text").set_value("The road was closed")
    widget(home.text_input, "explain_diary").set_value("CD 12, page 3")
    press(home, "explain_0")
    text = shown(home)
    assert not home.error and "CD 12, page 3" in text and cc.DNA_LATE in text


# An explained 48-hour flag with no case diary reference is still counted

MISSING = "1 flag explained without a case diary reference"


def as_review(book):
    return overview_review(events=[], findings=[], files=[], imported=False,
                           custody=[SimpleNamespace(action="EXHIBIT_ADD")],
                           exhibits=SimpleNamespace(exhibits=[only(book)]))


def test_an_explained_flag_without_a_diary_reference_is_counted_beside_the_open_ones(late, build):  # noqa: F811
    assert cases.open_flags(as_review(late)) == "1 flag needs explanation"
    explain(late)
    found = as_review(late)
    assert cases.open_flags(found) == f"0 flags need explanation, {MISSING}"
    assert MISSING in cases.overview(found)[-1].note
    _, printed = build()
    assert f"0 FLAGS NEED EXPLANATION, {MISSING.upper()}." in printed.text
    assert "1 without a case diary reference" in printed.text


def test_a_later_explanation_with_the_reference_ends_that_count(late):
    explain(late)
    explain(late, "CD 12, page 3")
    assert cases.open_flags(as_review(late)) == "0 flags need explanation"


def test_a_missing_diary_reference_keeps_the_exhibits_step_open_but_not_amber(late):
    explain(late)
    found = as_review(late)
    made = caseview.steps(found)
    step = next(s for s in made if s.name == caseview.EXHIBITS)
    assert (step.state, step.words) == (caseview.ATTENTION, "1 diary reference missing")
    look, words = caseview.status(found, made)
    assert look != "explain" and MISSING in words


def test_other_explained_flags_do_not_ask_for_a_diary_reference(book):  # noqa: F811
    record(book, SEAL_CHECKED, seal="S-9")
    explain(book)
    assert cases.open_flags(as_review(book)) == "0 flags need explanation"


def test_the_home_card_shows_the_missing_diary_reference_without_amber(late, log, monkeypatch):  # noqa: F811
    explain(late)
    monkeypatch.setattr(homeview, "load_review", lambda *_: as_review(late))
    monkeypatch.setattr(homeview, "CustodyLog", lambda *_: log)
    card, _ = homeview.look(None, None, "test")
    assert card.state == "later" and MISSING in card.words
