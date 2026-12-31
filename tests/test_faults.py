"""One failing test for each fault of the fault hunt. FAULTS.md lists them by number."""

import hashlib
import html
import unicodedata

import pytest

from caselens import exhibits, forms, lab, labview
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.knowledge import KnowledgeBase
from caselens.lab import APPROVED, RESULT
from pdfmaker import pdf_bytes
from test_exhibits import add, book, folders, log, only, register, retire  # noqa: F401
from test_forms import FINGERPRINT, digital, dna, outcome, reported, typed  # noqa: F401
from test_lab_results import EXAMINER, REVIEWER, TEXT, desk, path, timed  # noqa: F401
from test_report_exhibits import build, unprinted  # noqa: F401


# 1. A failed run could be hidden by taking the result back and typing a new one

@pytest.mark.parametrize("form, words", [
    (dna(positive=outcome("failed")), "Positive control: failed"),
    (dna(negative=outcome("not recorded")), "Negative control: not recorded"),
    (digital(hashes="mismatch"), "mismatch")])
def test_a_failed_run_taken_back_as_a_mistake_stays_in_view(typed, path, build, form, words):  # noqa: F811
    first = typed(form, "FIRST RUN TEXT").lab.current(RESULT)[0].sequence
    path.enter(RESULT, None, corrects=first, why="Wrong form")
    path.accept()
    good = {**form, "values": dna()["values"] if form["id"] == "dna" else {}}
    typed(good, "SECOND RUN TEXT")
    path.review()
    screen = html.unescape(labview.results_html(path.release()))
    report = reported(build)
    for shown in (screen, report):
        assert words in shown and f"entry {first}" in shown and "taken back" in shown
    assert "FIRST RUN TEXT" not in report


def test_a_failed_run_taken_back_is_not_in_the_report_before_a_release(typed, path, build):  # noqa: F811
    first = typed(dna(positive=outcome("failed"))).lab.current(RESULT)[0].sequence
    path.enter(RESULT, None, corrects=first, why="Wrong form")
    typed(dna())
    assert "Positive control" not in reported(build)


# 2. Taking the DNA mark back opened the release that its controls had blocked

@pytest.fixture
def for_dna(typed, book, path):  # noqa: F811
    path.accept()
    book.mark_dna(path.exhibit, True, "Blood swab", "Asha", only(book).seen)
    return lambda on: book.mark_dna(path.exhibit, on, "Changed", "Asha", only(book).seen)


def test_a_result_typed_while_marked_for_dna_keeps_the_dna_rules(typed, path, for_dna):  # noqa: F811
    typed(None)
    path.review()
    for_dna(False)
    with pytest.raises(ValueError, match="marked for DNA examination"):
        path.release()


def test_a_new_result_after_the_mark_was_taken_back_keeps_them_too(typed, path, for_dna):  # noqa: F811
    typed(dna(positive=outcome("failed")))
    for_dna(False)
    typed(FINGERPRINT)
    path.review()
    with pytest.raises(ValueError, match="without the examiner's statement"):
        path.release()


def test_the_statement_can_still_be_given_after_the_mark_was_taken_back(desk, path, for_dna):  # noqa: F811
    path.result()
    for_dna(False)
    desk(RESULT, timed(EXAMINER, 11, exhibit=path.exhibit, text=TEXT, form=FINGERPRINT, not_dna=True))
    path.review()
    assert path.release().lab.release_of(path.now())


def test_a_mark_set_and_taken_back_after_the_result_keeps_the_dna_rules(typed, path, for_dna):  # noqa: F811
    for_dna(False)
    typed(None)
    path.review()
    for_dna(True)
    for_dna(False)
    with pytest.raises(ValueError, match="marked for DNA examination"):
        path.release()


def test_a_mark_taken_back_before_any_result_asks_for_nothing(typed, path, for_dna):  # noqa: F811
    for_dna(False)
    typed(FINGERPRINT)
    path.review()
    assert path.release().lab.release_of(path.now())


# 3. A retired name could be given to somebody else

def test_a_name_retired_without_a_new_one_is_not_given_to_another_holder(book, app_db, log, tmp_path):  # noqa: F811
    retire(book, "Officer B")
    with pytest.raises(ValueError, match="already registered"):
        retire(book, "Officer A", "officer b")


def test_a_name_used_only_in_the_lab_record_needs_a_replacement(book, path):  # noqa: F811
    path.assign(by=REVIEWER)
    with pytest.raises(ValueError, match="is used in entry"):
        retire(book, REVIEWER)


# 4. Two ways of writing one name counted as two people

@pytest.mark.parametrize("name", ["Jose\u0301 Rao", "\uff2a\uff4f\uff53\u00e9 Rao",
                                  "Jose\u200d\u0301 Rao", "Jose\u034f\u0301 Rao", "Jose\u0301\ufe0f Rao", "Jos\u00e9\u3164 Rao"])
def test_a_name_that_only_looks_different_to_a_computer_is_the_same_person(name):
    plain = unicodedata.normalize("NFC", "Jose\u0301 Rao")
    assert name != plain and exhibits.same_name(name, plain)


def test_an_examiner_cannot_review_by_typing_the_name_another_way(path):  # noqa: F811
    path.accept()
    path.result(actor="Jos\u00e9 Rao")
    with pytest.raises(ValueError, match="second person"):
        path.review(actor="Jose\u0301 Rao")


# 6. A review that sent a result back could be made to disappear, so that an older approval counted again

def test_only_a_second_person_can_take_back_a_review(path):  # noqa: F811
    path.accept()
    path.result()
    path.review()
    sent_back = path.review(lab.REJECTED, reason="Look at the seal again", hour=13).lab.entries[-1]
    with pytest.raises(ValueError, match="second person"):
        path.enter(lab.REVIEW, None, actor=EXAMINER, corrects=sent_back.sequence, why="A slip")
    after = path.enter(lab.REVIEW, None, actor=REVIEWER, corrects=sent_back.sequence, why="A slip")
    assert after.lab.approval(path.now())


def test_a_review_is_not_moved_to_another_result(path):  # noqa: F811
    path.accept()
    path.result()
    path.review()
    first = path.now().sequence
    sent_back = path.review(lab.REJECTED, reason="Look at the seal again", hour=13).lab.entries[-1]
    other = path.enter(RESULT, timed(EXAMINER, 14, exhibit=path.exhibit, text="A second result")).lab
    other = other.current(RESULT)[-1].sequence
    assert other != first
    with pytest.raises(ValueError, match="belongs to another result"):
        path.enter(lab.REVIEW, timed(REVIEWER, 15, result=other, choice=APPROVED, reason=""),
                   actor=REVIEWER, corrects=sent_back.sequence, why="A slip")


@pytest.mark.parametrize("at", ["2026-12-08 11:30", None])
def test_a_result_sent_back_after_its_approval_is_not_released_whatever_time_was_typed(path, at):  # noqa: F811
    path.accept()
    path.result()
    path.review(hour=12)
    data = timed(REVIEWER, 0, result=path.now().sequence, choice=lab.REJECTED, reason="Wrong page")
    review = path.enter(lab.REVIEW, {**data, "at": at}, actor=REVIEWER)
    assert review.lab.sent_back(path.now()) and not review.lab.approval(path.now())
    with pytest.raises(ValueError, match="no approval"):
        path.release()
    path.review(hour=14)
    assert path.release(hour=15).lab.release_of(path.now())


# 7. A document of a case, or a report about one, could be approved into the knowledge base

@pytest.mark.parametrize("action", ["FILE_KEPT", "REPORT", "LETTER"])
def test_nothing_recorded_in_a_case_is_indexed(settings, case_id, tmp_path, action):
    conn = connect(settings, settings.test_database)
    try:
        folder = tmp_path / "sources"
        folder.mkdir()
        data = pdf_bytes(["Made-up text of a made-up case"])
        (folder / "case.pdf").write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        CustodyLog(conn, case_id, tmp_path / "anchors").append("Asha", action, None, digest)
        base = KnowledgeBase(CustodyLog(conn, case_id[:-1] + "x", tmp_path / "anchors"), folder)
        with pytest.raises(ValueError, match="never indexed"):
            base.approve("case.pdf", digest, "Asha", document="case", title="T", source="S", version="1",
                         date="2026", licence="L")
    finally:
        conn.close()


# 8. The reviewer was told only the first of two things that need a written reason

def test_the_reviewer_is_told_of_a_mismatch_and_of_differing_outcomes():
    form = forms.filled("digital", {"hashes": "mismatch"})
    version = lab.Entry(1, RESULT, {"form": form, "differ": {"differ_1_R2": "words"}}, "", None, None, "")
    assert "hashes" in lab.needs_reason(version) and "outcomes" in lab.needs_reason(version)
