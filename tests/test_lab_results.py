"""Examination, second-person review and release. Gates block only the release."""

import pytest

from caselens import caseview, custodychecks, lab, labview
from caselens.exhibits import HANDED_OVER, OPENED
from caselens.lab import (ACCEPTED, APPROVED, ASSIGNMENT, DECISION, NOTE, REJECTED, RELEASE, RESULT,
                          REVIEW, SENT_BACK, SUPERSEDED)
from caselens.review import load_review
from test_exhibits import (add, book, folders, log, only, record, register, retire)  # noqa: F401
from test_lab import decision

EXAMINER, REVIEWER = "Officer A", "Officer B"  # registered people
TEXT = "Example text for the demo, not a real result"


@pytest.fixture
def desk(app_db, log, tmp_path):  # noqa: F811
    def enter(kind, data, actor=EXAMINER, **options):
        review = load_review(app_db, log, tmp_path)
        lab.Lab(log).record(review, kind, data, actor, review.lab.seen if review.lab else 0,
                            True, **options)
        return load_review(app_db, log, tmp_path)
    return enter


def timed(by, hour, **more):
    return {"by": by, "at": f"2026-12-08 {hour:02}:00", "zone": "Asia/Kolkata", **more}


@pytest.fixture
def path(desk, book):  # noqa: F811
    """The usual way, one step at a time."""
    class Path:
        exhibit = only(book).id
        enter = staticmethod(desk)

        def accept(self, choice=ACCEPTED, at="2026-12-07 13:00", reason=""):
            return desk(DECISION, decision(self.exhibit, choice, at=at, reason=reason))

        def assign(self, by=EXAMINER, **options):
            return desk(ASSIGNMENT, timed(by, 9, exhibit=self.exhibit), **options)

        def note(self, by=EXAMINER, text="Looked at it", **options):
            return desk(NOTE, timed(by, 10, exhibit=self.exhibit, text=text), **options)

        def result(self, text=TEXT, by=EXAMINER, **options):
            return desk(RESULT, timed(by, 11, exhibit=self.exhibit, text=text), **options)

        def review(self, choice=APPROVED, by=REVIEWER, actor=REVIEWER, reason="", hour=12, **options):
            return desk(REVIEW, timed(by, hour, result=self.now().sequence, choice=choice,
                                      reason=reason), actor=actor, **options)

        def release(self, by=REVIEWER, actor=REVIEWER, hour=13):
            return desk(RELEASE, timed(by, hour, result=self.now().sequence), actor=actor)

        def now(self):
            return lab.Lab(book.log).read().current(RESULT)[-1]
    return Path()


def released(path):
    path.accept()
    path.result()
    path.review()
    return path.release()


def labels(review):
    state = review.lab
    return [label for r in state.current(RESULT) for _, label in state.shown(r)]


def test_the_usual_way_ends_in_a_release(path):
    path.accept()
    path.assign()
    path.note()
    assert labels(path.result()) == ["not released"]
    assert labels(path.review()) == ["not released"]
    review = path.release()
    assert labels(review) == ["released"] and not review.problems
    page = labview.results_html(review)
    assert TEXT in page and "Typed by the examiner. Not checked by CaseLens." in page
    assert "Officer B" in page


# Results are only what was typed

def test_a_result_is_kept_exactly_as_typed(path):
    text = "Line one,  two spaces\n\n  indented <b>line</b>"
    review = path.result(text)
    assert path.now().data["text"] == text
    page = labview.results_html(review)
    assert "&lt;b&gt;line" in page and "<b>line" not in page and "two spaces\n\n  indented" in page


@pytest.mark.parametrize("text", ["", " \n ", "hidden\u202etext", "x" * (lab.MAX_RESULT + 1)])
def test_a_result_that_cannot_be_kept_as_typed_is_refused(path, text):
    with pytest.raises(ValueError, match="the result"):
        path.result(text)


# Gates

def test_nothing_before_a_release_is_blocked_by_a_missing_step(path):
    path.note()
    path.result()
    review = path.review()
    assert review.lab.standing_decision(path.exhibit) is None and not review.problems


def test_a_release_names_everything_that_is_missing(path):
    path.result()
    with pytest.raises(ValueError, match="not accepted.*no approval"):
        path.release()
    path.accept()
    with pytest.raises(ValueError, match="no approval"):
        path.release()
    path.review(REJECTED, reason="Page missing")
    with pytest.raises(ValueError, match="no approval"):
        path.release()
    path.review(hour=13)
    path.accept(SENT_BACK, at="2026-12-08 08:00", reason="Seal torn")
    with pytest.raises(ValueError, match="not accepted"):
        path.release()


def test_a_corrected_result_needs_a_new_approval(path):
    path.accept()
    path.result()
    path.review()
    review = path.result("Better", corrects=path.now().sequence, why="Typing error")
    assert lab.blocked(review.lab, review.exhibits, path.now()) == [lab.NO_APPROVAL]
    with pytest.raises(ValueError, match="no approval"):
        path.release()


def test_an_approval_taken_back_no_longer_counts(path):
    path.accept()
    path.result()
    approval = path.review().lab.current(REVIEW)[0]
    path.enter(REVIEW, None, corrects=approval.sequence, why="Wrong result")
    with pytest.raises(ValueError, match="no approval"):
        path.release()


def test_open_flags_do_not_block_a_release_and_are_counted_beside_it(path, book):  # noqa: F811
    record(book, HANDED_OVER, receiver="Lab desk", seal="S-9")
    flags = custodychecks.check(only(book))
    review = released(path)
    assert flags and custodychecks.check(only(book)) == flags
    assert f"{len(flags)} flags on EX-1 need explanation" in labview.results_html(review)


def test_a_custody_event_can_be_recorded_at_any_point(path, book):  # noqa: F811
    released(path)
    record(book, OPENED, at="2026-12-09 10:00", reason="Opened after the release")
    assert only(book).events[-1].reason == "Opened after the release"


def test_a_release_cannot_come_before_its_approval(path):
    path.accept()
    path.result()
    path.review(hour=14)
    with pytest.raises(ValueError, match="time of the release"):
        path.release(hour=13)


# The second person

@pytest.mark.parametrize("step", ["assign", "note", "result"])
def test_nobody_reviews_an_exhibit_they_worked_on(path, step):
    path.result()
    getattr(path, step)(by=REVIEWER)
    with pytest.raises(ValueError, match="who reviewed it"):
        path.review()


def test_whoever_typed_the_notes_or_results_cannot_enter_the_review(path):
    path.result(by=EXAMINER, actor="Asha")
    with pytest.raises(ValueError, match="your name"):
        path.review(actor=" asha ")
    path.review(actor=REVIEWER)


def test_a_replaced_name_is_the_same_person(path, book):  # noqa: F811
    path.result(by=REVIEWER)
    retire(book, REVIEWER, "Officer Bee")
    for name, actor in (("Officer Bee", "Asha"), ("Driver D", "officer b")):
        with pytest.raises(ValueError, match="who reviewed it|your name"):
            path.review(by=name, actor=actor)


def test_work_that_was_corrected_still_counts(path):
    path.result()
    first = path.note(by=REVIEWER).lab.current(NOTE)[0]
    path.enter(NOTE, None, corrects=first.sequence, why="Wrong exhibit")
    with pytest.raises(ValueError, match="who reviewed it"):
        path.review()


def test_an_approval_stops_counting_if_the_reviewer_then_works_on_the_exhibit(path):
    path.accept()
    path.result()
    path.review()
    path.note(by=REVIEWER)
    with pytest.raises(ValueError, match="who released it|second person"):
        path.release()
    review = path.release_state = path.enter(NOTE, timed(EXAMINER, 15, exhibit=path.exhibit, text="x"))
    assert lab.NOT_SECOND in lab.blocked(review.lab, review.exhibits, path.now())


def test_sending_a_result_back_needs_a_reason_and_stays(path):
    path.result()
    with pytest.raises(ValueError, match="the reason"):
        path.review(REJECTED)
    path.review(REJECTED, reason="Page missing")
    review = path.review(hour=13)
    assert "Page missing" in labview.results_html(review)


# After a release

def test_a_released_result_that_is_corrected_stays_visible_as_superseded(path):
    released(path)
    first = path.now()
    review = path.result("Second version", corrects=first.sequence, why="Wrong unit")
    assert SUPERSEDED == "superseded, new version not yet released"
    assert [(v.data["text"], label) for v, label in review.lab.shown(path.now())] == [
        (TEXT, SUPERSEDED), ("Second version", "not released")]
    page = labview.results_html(review)
    assert TEXT in page and SUPERSEDED in page and "Second version" in page
    path.review(hour=14)
    review = path.release(hour=15)
    assert [label for _, label in review.lab.shown(path.now())] == [
        "superseded by version 2", "released"]
    assert len(review.lab.releases(path.now())) == 2
    page = labview.results_html(review)
    assert TEXT in page and page.count("Released by") == 2  # the release history


def test_every_released_version_stays_when_there_are_several_corrections(path):
    released(path)
    for text in ("Second", "Third"):
        review = path.result(text, corrects=path.now().sequence, why="Again")
    assert [(v.data["text"], label) for v, label in review.lab.shown(path.now())] == [
        (TEXT, SUPERSEDED), ("Third", "not released")]


def test_what_was_released_cannot_be_taken_back_or_changed(path):
    state = released(path).lab
    for kind in (RESULT, REVIEW, RELEASE):
        entry, = state.current(kind)
        assert state.locked(entry, None)
        with pytest.raises(ValueError, match="released"):
            path.enter(kind, None, corrects=entry.sequence, why="Mistake")
    assert not state.locked(state.current(RESULT)[0], {})  # but the result can be corrected
    with pytest.raises(ValueError, match="already released"):
        path.release()


def test_a_correction_cannot_move_a_result_to_another_exhibit(path, book, app_db, log, tmp_path):  # noqa: F811
    path.result()
    add(book, app_db, log, tmp_path, number="EX-2")
    other = book.read().exhibits[1].id
    with pytest.raises(ValueError, match="exhibit"):
        path.enter(RESULT, timed(EXAMINER, 11, exhibit=other, text="x"),
                   corrects=path.now().sequence, why="Moved")


# The step

def test_the_step_names_the_first_open_thing(path):
    def words(review):
        return next((s.state, s.words) for s in caseview.steps(review) if s.name == caseview.LAB)

    assert words(path.accept()) == (caseview.ATTENTION, "1 without a result")
    assert words(path.result()) == (caseview.ATTENTION, "1 to review")
    assert words(path.review()) == (caseview.ATTENTION, "1 to release")
    assert words(path.release()) == (caseview.DONE, "1 released")
    assert words(path.result("New", corrects=path.now().sequence, why="x")) == (
        caseview.ATTENTION, "1 to review")


def test_a_released_version_cannot_be_reviewed_again(path):
    released(path)
    with pytest.raises(ValueError, match="already released"):
        path.review(REJECTED, reason="Second thoughts", hour=14)


def test_a_result_sent_back_waits_for_a_correction_not_for_a_review(path):
    path.accept()
    path.result()
    steps = caseview.steps(path.review(REJECTED, reason="Page missing"))
    assert next(s.words for s in steps if s.name == caseview.LAB) == "1 to correct"
