"""Withdrawing a released result: a new entry, never an undo."""

import pytest

from caselens import caseview, lab, labview
from caselens.lab import (APPROVED, NOTE, REJECTED, RELEASE, RESULT, REVIEW, SUPERSEDED, WITHDRAWAL)
from test_exhibits import book, folders, log  # noqa: F401
from test_lab_results import (EXAMINER, REVIEWER, TEXT, desk, labels, path, released,  # noqa: F401
                              timed)


def withdraw(path, by=REVIEWER, actor=REVIEWER, reason="Wrong unit", hour=14, result=None):  # noqa: F811
    result = result or path.now().sequence
    return path.enter(WITHDRAWAL, timed(by, hour, result=result, reason=reason), actor=actor)


def test_a_withdrawn_result_stays_visible_with_who_when_and_why(path):  # noqa: F811
    released(path)
    review = withdraw(path)
    assert labels(review) == ["withdrawn"] and not review.problems
    page = labview.results_html(review)
    assert TEXT in page and "Version 1: withdrawn" in page and "Released by Officer B" in page
    assert "Withdrawn by Officer B, 2026-12-08 14:00" in page and "Reason: Wrong unit" in page


@pytest.mark.parametrize("reason", ["", "  "])
def test_a_withdrawal_needs_a_reason(path, reason):  # noqa: F811
    released(path)
    with pytest.raises(ValueError, match="the reason"):
        withdraw(path, reason=reason)


def test_only_what_is_released_now_can_be_withdrawn(path):  # noqa: F811
    path.accept()
    path.result()
    with pytest.raises(ValueError, match="released now"):
        withdraw(path)
    path.review()
    path.release()
    withdraw(path)
    with pytest.raises(ValueError, match="released now"):
        withdraw(path, hour=15)


def test_a_withdrawal_cannot_come_before_the_release(path):  # noqa: F811
    released(path)
    with pytest.raises(ValueError, match="time of the withdrawal"):
        withdraw(path, hour=12)


def test_a_withdrawal_needs_a_second_person_too(path):  # noqa: F811
    released(path)
    with pytest.raises(ValueError, match="who withdrew it"):
        withdraw(path, by=EXAMINER)
    with pytest.raises(ValueError, match="your name"):
        withdraw(path, actor=EXAMINER)


def test_it_can_only_be_released_again_after_a_new_review(path):  # noqa: F811
    released(path)
    withdraw(path)
    with pytest.raises(ValueError, match="needs a new review"):
        path.release(hour=15)
    with pytest.raises(ValueError, match="time of the review"):
        path.review(hour=13)  # before the withdrawal, so not a new review
    path.review(REJECTED, reason="Still wrong", hour=15)
    with pytest.raises(ValueError, match="needs a new review|no approval"):
        path.release(hour=16)
    path.review(APPROVED, hour=16)
    review = path.release(hour=17)
    assert labels(review) == ["released"] and len(review.lab.releases(path.now())) == 2
    page = labview.results_html(review)
    assert page.count("Released by") == 2 and page.count("Withdrawn by") == 1
    assert "Reason: Wrong unit" in page
    assert labels(withdraw(path, hour=18)) == ["withdrawn"]  # and it can be withdrawn again


def test_a_release_with_an_unknown_approval_time_is_not_before_the_withdrawal(path):  # noqa: F811
    released(path)
    withdraw(path)
    data = timed(REVIEWER, 15, result=path.now().sequence, choice=APPROVED, reason="")
    path.enter(REVIEW, {**data, "at": None}, actor=REVIEWER)
    with pytest.raises(ValueError, match="time of the release"):
        path.release(hour=13)


def test_the_first_review_cannot_be_corrected_into_a_new_one(path):  # noqa: F811
    review = released(path)
    old, = review.lab.current(REVIEW)
    withdraw(path)
    data = timed(REVIEWER, 15, result=path.now().sequence, choice=APPROVED, reason="")
    with pytest.raises(ValueError, match="released"):
        path.enter(REVIEW, data, actor=REVIEWER, corrects=old.sequence, why="Later")


def test_a_withdrawal_a_release_and_the_result_cannot_be_taken_back(path):  # noqa: F811
    released(path)
    state = withdraw(path).lab
    for kind in (WITHDRAWAL, RELEASE, RESULT):
        with pytest.raises(ValueError, match="released"):
            path.enter(kind, None, corrects=state.current(kind)[0].sequence, why="Mistake")


def test_a_withdrawn_version_stays_withdrawn_when_the_result_is_corrected(path):  # noqa: F811
    released(path)
    withdraw(path)
    review = path.result("Second", corrects=path.now().sequence, why="Unit")
    assert labels(review) == ["withdrawn", "not released"]
    path.review(hour=15)
    assert labels(path.release(hour=16)) == ["withdrawn", "released"]


def test_a_superseded_version_can_be_withdrawn_until_a_later_one_is_released(path):  # noqa: F811
    released(path)
    first = path.now().sequence
    assert labels(path.result("Second", corrects=first, why="Unit")) == [SUPERSEDED, "not released"]
    assert labels(withdraw(path, result=first)) == ["withdrawn", "not released"]
    path.review(hour=15)
    path.release(hour=16)
    third = path.result("Third", corrects=path.now().sequence, why="Again")
    assert labels(third) == ["withdrawn", SUPERSEDED, "not released"]
    with pytest.raises(ValueError, match="released now"):
        withdraw(path, result=first, hour=17)


def test_work_after_a_withdrawal_still_rules_a_reviewer_out(path):  # noqa: F811
    released(path)
    withdraw(path)
    path.note(by=REVIEWER)
    with pytest.raises(ValueError, match="who reviewed it"):
        path.review(hour=15)
    assert path.enter(NOTE, timed(EXAMINER, 15, exhibit=path.exhibit, text="x")).lab


def test_the_step_shows_a_withdrawn_result(path):  # noqa: F811
    def words(review):
        return next((s.state, s.words) for s in caseview.steps(review) if s.name == caseview.LAB)

    released(path)
    assert words(withdraw(path)) == (caseview.ATTENTION, "1 withdrawn")
    assert words(path.review(hour=15)) == (caseview.ATTENTION, "1 to release")
