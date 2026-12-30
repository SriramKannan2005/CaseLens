"""The lab section of the report: only what was released, and it is marked as it stands."""

import re

import pytest

from caselens import lab, report
from caselens.custodychecks import check
from caselens.exhibits import HANDED_OVER
from caselens.lab import NOTE, QUESTION, REJECTED, RESULT, SENT_BACK, SUPERSEDED, WITHDRAWN
from caselens.pdftext import read_pages
from test_exhibits import book, folders, log, only, record  # noqa: F401
from test_lab_results import (EXAMINER, REVIEWER, TEXT, desk, path, released, timed)  # noqa: F401
from test_lab_withdrawal import withdraw
from test_report_exhibits import build, demo, unprinted  # noqa: F401

NOT_RELEASED = "results not released"


def section(made):
    """The lab section as plain words, and nothing else of the page."""
    page = made.data.decode("utf-8")
    assert page.count("<h2>Lab workflow</h2>") == 1
    inner = page.split("<h2>Lab workflow</h2>")[1].split("<h2>")[0]
    return " ".join(re.sub(r"<[^>]+>", " ", inner).split())


def whole(made):
    return made.data.decode("utf-8")


def test_before_a_release_results_and_notes_are_left_out(path, build):  # noqa: F811
    path.accept()
    path.note(text="Secret note")
    path.result("Secret result")
    path.review(REJECTED, reason="Secret reason")
    made, _ = build()
    assert NOT_RELEASED in section(made)
    assert "Secret" not in whole(made)


def test_an_approved_result_is_not_a_released_one(path, build):  # noqa: F811
    path.accept()
    path.result("Secret result")
    path.review()
    made, _ = build()
    assert NOT_RELEASED in section(made) and "Secret" not in whole(made)


def test_a_released_result_has_its_people_flags_and_label(path, book, build):  # noqa: F811
    record(book, HANDED_OVER, receiver="Lab desk", seal="S-9")
    path.note(text="Opened the box")
    released(path)
    text = section(build()[0])
    waiting = len(check(only(book)))
    assert waiting and f"{waiting} flags on EX-1 need explanation" in text
    for words in (TEXT, "Version 1: released", lab.AS_TYPED, "Approved by Officer B",
                  "Released by Officer B", "Identity is not verified", "Opened the box"):
        assert words in text, words
    assert NOT_RELEASED not in text


def test_a_superseded_version_is_marked_and_the_newer_one_left_out(path, build):  # noqa: F811
    released(path)
    path.result("Secret newer text", corrects=path.now().sequence, why="Secret why")
    path.review(REJECTED, reason="Secret reason", hour=14)
    made, _ = build()
    text = section(made)
    assert TEXT in text and f"Version 1: {SUPERSEDED}" in text and "Version 2" not in text
    assert "Secret" not in whole(made)


def test_a_withdrawn_version_is_marked_with_who_when_and_why(path, build):  # noqa: F811
    path.note(text="Opened the box")
    released(path)
    withdraw(path)
    path.review(REJECTED, reason="Secret reason", hour=15)
    made, _ = build()
    text = section(made)
    assert f"Version 1: {WITHDRAWN}" in text and TEXT in text
    assert "Withdrawn by Officer B, 2026-12-08 14:00 Asia/Kolkata" in text
    assert "Reason: Wrong unit" in text and "Secret" not in whole(made)
    assert "Note 1: withdrawn" in text and "Opened the box" in text


def test_a_later_released_version_is_shown_with_the_first(path, build):  # noqa: F811
    released(path)
    path.result("Second text", corrects=path.now().sequence, why="Unit")
    path.review(hour=14)
    path.release(hour=15)
    text = section(build()[0])
    assert "Version 1: superseded by version 2" in text and "Version 2: released" in text
    assert TEXT in text and "Second text" in text


def test_another_result_that_is_not_released_is_only_counted(path, build):  # noqa: F811
    released(path)
    path.result("Secret second result")
    made, _ = build()
    assert "1 more result on this exhibit is not released" in section(made)
    assert "Secret" not in whole(made)


# Notes are released with a result on the same exhibit, as they stood then

def test_a_note_made_after_the_release_is_left_out(path, build):  # noqa: F811
    path.note(text="Opened the box")
    released(path)
    path.note(text="Secret later note")
    made, _ = build()
    assert "Note 1: released" in section(made) and "Secret" not in whole(made)


def test_a_note_corrected_after_the_release_shows_the_released_text(path, build):  # noqa: F811
    path.note(text="Opened the box")
    review = released(path)
    note, = review.lab.current(NOTE)
    path.note(text="Secret newer note", corrects=note.sequence, why="Secret why")
    made, _ = build()
    assert f"Note 1: {SUPERSEDED}" in section(made) and "Opened the box" in section(made)
    assert "Secret" not in whole(made)


def test_a_note_taken_back_after_the_release_stays_and_says_so(path, build):  # noqa: F811
    path.note(text="Opened the box")
    note, = released(path).lab.current(NOTE)
    path.enter(NOTE, None, corrects=note.sequence, why="Wrong exhibit")
    assert "Note 1: released, taken back since" in section(build()[0])


def test_a_note_taken_back_before_the_release_is_left_out(path, build):  # noqa: F811
    note, = path.note(text="Secret note").lab.current(NOTE)
    path.enter(NOTE, None, corrects=note.sequence, why="Secret why")
    released(path)
    assert "Secret" not in whole(build()[0])


# The steps before the examination

def test_the_request_the_submission_and_the_decision_are_shown(path, build):  # noqa: F811
    path.accept(SENT_BACK, reason="Seal torn")
    text = section(build()[0])
    assert "Questions: no question recorded" in text and "Submitted: not recorded" in text
    assert "Returned to the sender by" in text and "Reason: Seal torn" in text
    path.enter(QUESTION, {"text": "Is it <b>blood</b>?", "exhibits": [path.exhibit]})
    made, _ = build()
    assert "&lt;b&gt;blood" in whole(made) and "<b>blood" not in whole(made)


def test_typed_lines_and_spaces_stay_as_typed(path, build):  # noqa: F811
    path.accept()
    path.result("Line one\n\tline <i>two</i>")
    path.review()
    path.release()
    assert "Line one\n\tline &lt;i&gt;two&lt;/i&gt;" in whole(build()[0])


def test_a_failed_check_leaves_the_lab_section_out(path, build):  # noqa: F811
    released(path)
    next(lab.LABS.rglob("*.json")).write_bytes(b"{}")
    made, page = build()
    assert "CHECKS FAILED" in page.text and "Lab workflow" not in page.headings
    assert TEXT not in whole(made)


def test_a_case_without_a_lab_record_has_no_lab_section(book, build):  # noqa: F811
    assert "Lab workflow" not in build()[1].headings


def test_the_demo_shows_its_released_examples(build, demo):  # noqa: F811
    made, page = build()
    text = section(made)
    assert text.count(TEXT) == 3 and text.count(NOT_RELEASED) == 5
    assert "the phone was opened" in text and "the swab box was opened" in text  # both with a result
    assert "39 entries" in page.text and "Results released: 3" in page.text
    # A result with no form, a rerun after a failed control, and two examiners who differ.
    assert text.count(lab.NO_FORM_USED) == 1
    assert "was replaced and never released. Positive control: failed. Its results are not shown." in text
    assert "Example run 2" in text and "Example run 1" not in text
    assert "Identification" in text and "Inconclusive" in text and "Candidate AB-7" in text
    # The face comparison waits for the second examiner, so nothing of it is told.
    assert "ossible lead" not in whole(made) and "Face 1" not in whole(made)
    assert "1 comparison record on this exhibit is not released" in text


def test_the_real_pdf_holds_the_released_result(app_db, log, demo, tmp_path):  # noqa: F811
    pages = [p["text"] for p in read_pages(report.build_report(app_db, log, tmp_path, "a").data)]
    words = " ".join(" ".join(pages).split())
    assert TEXT in words and "Identity is not verified" in words
    assert "Positive control: failed. Its results are not shown." in words and "Face 1" not in words
