"""The request, the submission and the desk's seal check, kept in the case's custody log."""

import dataclasses
from datetime import datetime, timezone

import pytest

from caselens import cases, caseview, custodychecks, exhibits, lab, labview
from caselens.exhibits import HANDED_OVER, OPENED, RECEIVED, RESEALED, RETURNED
from caselens.importer import import_case
from caselens.lab import ACCEPTED, DECISION, QUESTION, SENT_BACK, SUBMISSION
from caselens.review import load_review
from ownclip import write_own_case
from test_exhibits import (add, book, folders, log, only, record, register, retire)  # noqa: F401

@pytest.fixture
def desk(app_db, log, tmp_path):  # noqa: F811
    """enter(kind, data, ...) makes one entry through the real code."""
    def enter(kind, data, simulated=True, **options):
        review = load_review(app_db, log, tmp_path)
        lab.Lab(log).record(review, kind, data, "Asha", options.pop(
            "seen", review.lab.seen if review.lab else 0), simulated, **options)
        return load_review(app_db, log, tmp_path)
    return enter


def question(*ids, text="Is there blood on it?"):
    return {"text": text, "exhibits": list(ids)}


def submission(*ids, at="2026-12-07 12:00", **changes):
    return {**dict.fromkeys(lab.LETTER_FIELDS, ""), "exhibits": list(ids), "at": at,
            "zone": "Asia/Kolkata", "enclosures": [], **changes}


def decision(exhibit, choice=ACCEPTED, at="2026-12-07 13:00", by="Officer B", reason=""):
    return {"exhibit": exhibit, "choice": choice, "by": by, "at": at, "zone": "Asia/Kolkata",
            "reason": reason}


# Requests

def test_a_question_can_come_before_any_exhibit_and_starts_a_simulated_case(desk, log):  # noqa: F811
    review = desk(QUESTION, question())
    found, = review.lab.current(QUESTION)
    assert found.data["text"] == "Is there blood on it?" and found.actor == "Asha"
    assert log.entries()[-1].action == "LAB_QUESTION"
    assert not review.problems and not review.empty and review.data_label == "SIMULATED DATA"


def test_a_question_needs_text_a_name_and_known_exhibits(desk, book, log):  # noqa: F811
    before = len(log.entries())
    with pytest.raises(ValueError, match="the question"):
        desk(QUESTION, question(text="  "))
    with pytest.raises(ValueError, match="exhibits: "):
        desk(QUESTION, question(999))
    with pytest.raises(ValueError, match="made-up"):
        desk(QUESTION, question(), simulated=False)
    assert len(log.entries()) == before


def test_a_correction_is_a_new_entry_and_keeps_the_number(desk, log):  # noqa: F811
    first = desk(QUESTION, question()).lab.current(QUESTION)[0]
    desk(QUESTION, question(text="Second"))
    before = log.entries()
    with pytest.raises(ValueError, match="why this"):
        desk(QUESTION, question(text="Better"), corrects=first.sequence)
    state = desk(QUESTION, question(text="Better"), corrects=first.sequence, why="Typing error").lab
    assert log.entries()[:-1] == before
    assert [(state.number(e), e.data["text"]) for e in state.current(QUESTION)] == [
        (1, "Better"), (2, "Second")]
    assert first in state.entries and state.standing(first) == "corrected by entry 3"
    with pytest.raises(ValueError, match="cannot be corrected"):  # it no longer counts
        desk(QUESTION, question(text="Again"), corrects=first.sequence, why="x")


def test_a_question_taken_back_stays_in_the_history_and_its_number_is_not_used_again(desk):
    first = desk(QUESTION, question()).lab.entries[0]
    state = desk(QUESTION, None, corrects=first.sequence, why="Asked by mistake").lab
    assert state.current(QUESTION) == [] and len(state.entries) == 2
    state = desk(QUESTION, question(text="Next")).lab
    assert state.number(state.current(QUESTION)[0]) == 2
    with pytest.raises(ValueError, match="only a correction"):
        desk(QUESTION, None)


def test_a_change_made_elsewhere_is_noticed(desk):
    desk(QUESTION, question())
    with pytest.raises(ValueError, match="has changed since"):
        desk(QUESTION, question(text="Late"), seen=0)


def test_an_exhibit_with_no_question_says_so_and_blocks_nothing(desk, book):  # noqa: F811
    exhibit = only(book)
    review = desk(SUBMISSION, submission(exhibit.id))
    assert review.lab.questions(exhibit.id) == [] and not review.problems
    assert "no question recorded" in labview.board_html(review)
    review = desk(QUESTION, question(exhibit.id))
    assert "no question recorded" not in labview.board_html(review)


# Submission

def test_a_submission_keeps_what_was_typed_and_what_was_left_out(desk, book):  # noqa: F811
    review = desk(SUBMISSION, submission(only(book).id, laboratory="Example FSL",
                                         enclosures=[lab.ENCLOSURES[0]]))
    found, = review.lab.current(SUBMISSION)
    assert found.data["laboratory"] == "Example FSL" and found.data["memo"] == ""
    assert found.at == datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
    assert found.data["enclosures"] == [lab.ENCLOSURES[0]]


@pytest.mark.parametrize("change, message", [
    ({"exhibits": []}, "exhibits: "), ({"at": ""}, "time of the submission"),
    ({"enclosures": ["A bribe"]}, "enclosure"), ({"zone": "Mars"}, "time zone")])
def test_a_submission_that_makes_no_sense_is_refused(desk, book, change, message):  # noqa: F811
    with pytest.raises(ValueError, match=message):
        desk(SUBMISSION, {**submission(only(book).id), **change})


def test_the_seal_is_the_one_recorded_when_it_was_submitted(desk, book):  # noqa: F811
    record(book, OPENED, at="2026-12-08 10:00", reason="Examined")
    record(book, RESEALED, at="2026-12-08 11:00", seal="S-200")
    when = datetime(2026, 12, 7, 6, 30, tzinfo=timezone.utc)
    assert lab.seal_at(only(book), when) == "S-100"
    assert lab.seal_at(only(book), None) == "S-200"  # no time given: as the record stands now
    record(book, OPENED, at="2026-12-08 12:00", seal="S-200", reason="Again")
    assert lab.seal_at(only(book), None) == ""


# The seal check

def test_an_exhibit_can_be_accepted_or_sent_back_with_a_reason(desk, book):  # noqa: F811
    exhibit = only(book)
    with pytest.raises(ValueError, match="the reason"):
        desk(DECISION, decision(exhibit.id, SENT_BACK))
    state = desk(DECISION, decision(exhibit.id, SENT_BACK, reason="Seal number differs")).lab
    assert state.standing_decision(exhibit.id).data["choice"] == SENT_BACK
    review = desk(DECISION, decision(exhibit.id, at="2026-12-09 13:00"))
    assert review.lab.standing_decision(exhibit.id).data["choice"] == ACCEPTED
    page = labview.board_html(review)
    assert "Seal number differs" in page and page.count("Officer B") == 2  # both are visible


def test_a_return_entered_late_does_not_undo_a_later_acceptance(desk, book):  # noqa: F811
    exhibit = only(book)
    desk(DECISION, decision(exhibit.id, at="2026-12-09 13:00"))
    review = desk(DECISION, decision(exhibit.id, SENT_BACK, at="2026-12-08 13:00", reason="Torn bag"))
    assert review.lab.standing_decision(exhibit.id).data["choice"] == ACCEPTED


def test_accepting_clears_no_flag_and_no_step_is_needed_before_it(desk, book):  # noqa: F811
    record(book, HANDED_OVER, receiver="Lab desk", seal="S-999")
    before = custodychecks.check(only(book))
    assert before
    review = desk(DECISION, decision(only(book).id))
    assert custodychecks.check(only(book)) == before and not review.problems
    page = labview.board_html(review)
    assert "Submission" in page and "not recorded" in page


def test_every_custody_event_can_be_recorded_whatever_the_lab_record_says(desk, book):  # noqa: F811
    desk(DECISION, decision(only(book).id, SENT_BACK, reason="Seal number differs"))
    for kind in exhibits.KINDS:
        record(book, kind, reason="Because", receiver="Lab desk"
               if kind in (HANDED_OVER, RECEIVED, RETURNED) else "")
    assert len(only(book).events) == len(exhibits.KINDS) + 1


@pytest.mark.parametrize("change, message", [
    ({"choice": "maybe"}, "accept"), ({"by": "Nobody"}, "who decided"), ({"by": "Lab desk"}, "who decided"),
    ({"at": ""}, "time of the decision"), ({"exhibit": 999}, "exhibit")])
def test_a_decision_that_makes_no_sense_is_refused(desk, book, change, message):  # noqa: F811
    with pytest.raises(ValueError, match=message):
        desk(DECISION, {**decision(only(book).id), **change})


def test_a_replaced_name_is_shown_both_ways(desk, book):  # noqa: F811
    desk(DECISION, decision(only(book).id))
    retire(book, "Officer B", "Officer Bee")
    review = desk(QUESTION, question())
    assert "Officer B (now Officer Bee)" in labview.board_html(review)


# The checks, and other parts of a case

def test_a_changed_or_missing_file_fails_the_checks_and_withholds_the_record(
        desk, book, app_db, log, tmp_path):  # noqa: F811
    desk(QUESTION, question(text="A question to hide"))
    file, = (tmp_path / "lab").rglob("*.json")
    kept = file.read_bytes()
    for change in (lambda: file.write_bytes(kept.replace(b"hide", b"show")), file.unlink):
        change()
        review = load_review(app_db, log, tmp_path)
        assert any("lab file of custody log entry" in p for p in review.problems)
        with pytest.raises(ValueError):
            desk(QUESTION, question(text="More"))
        step = next(s for s in caseview.steps(review) if s.name == caseview.LAB)
        assert step.state == caseview.WITHHELD


def test_typed_text_is_escaped(desk, book):  # noqa: F811
    exhibit = only(book)
    desk(QUESTION, question(exhibit.id, text="<b>bold</b>"))
    review = desk(DECISION, decision(exhibit.id, SENT_BACK, reason="<script>x</script>"))
    page = labview.board_html(review) + labview.history_html(review)
    assert "&lt;b&gt;bold" in page and "<b>bold" not in page and "<script" not in page


def test_an_own_experiment_has_no_lab_record_either_way(app_db, log, tmp_path, desk):  # noqa: F811
    desk(QUESTION, question())
    folder = tmp_path / "own"
    write_own_case(folder)
    with pytest.raises(ValueError, match="simulated"):
        import_case(app_db, log, folder, "Asha")


def test_the_step_is_unused_until_something_is_entered(desk, book, app_db, log, tmp_path):  # noqa: F811
    def step(review):
        return next((s.state, s.words) for s in caseview.steps(review) if s.name == caseview.LAB)

    exhibit = only(book)
    assert step(load_review(app_db, log, tmp_path)) == (caseview.UNUSED, "Not used")
    assert step(desk(QUESTION, question(exhibit.id))) == (caseview.ATTENTION, "Not submitted")
    assert step(desk(SUBMISSION, submission(exhibit.id))) == (caseview.ATTENTION, "1 to check in")
    assert step(desk(DECISION, decision(exhibit.id, SENT_BACK, reason="Torn"))) == (
        caseview.ATTENTION, "1 sent back")
    assert step(desk(DECISION, decision(exhibit.id, at="2026-12-08 09:00"))) == (
        caseview.ATTENTION, "1 without a result")


def test_an_entry_does_not_change_the_flags_of_a_case(desk, book, app_db, log, tmp_path):  # noqa: F811
    before = cases.open_flags(load_review(app_db, log, tmp_path))
    assert cases.open_flags(desk(SUBMISSION, submission(only(book).id))) == before
