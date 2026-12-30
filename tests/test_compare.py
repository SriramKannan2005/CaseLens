"""The comparison register: codes, a locked first record, two blind examiners, and the release."""

import html
import re

import pytest

from caselens import compare, lab, labview
from caselens.compare import (CANDIDATES, COMPARISON, FIRST, PERSON, QUESTIONED, REFERENCE, SECOND,
                              SHOWN)
from caselens.exhibits import PERSON as HUMAN
from caselens.lab import RESULT
from caselens.review import load_review
from test_exhibits import add, book, folders, log, only  # noqa: F401
from test_lab_report import section, whole
from test_lab_results import EXAMINER, REVIEWER, TEXT, desk, path, timed  # noqa: F401
from test_report_exhibits import build, unprinted  # noqa: F401

OTHER = "Examiner C"  # the second examiner
FINGERPRINT = "fingerprint"


@pytest.fixture
def register(desk, book, path, app_db, log, tmp_path):  # noqa: F811
    """One questioned print on EX-1 and one reference sample, EX-2, of person P-1."""
    book.register(load_review(app_db, log, tmp_path), OTHER, HUMAN, "Asha", True)
    add(book, app_db, log, tmp_path, number="EX-2", type="reference sample")

    class Register:
        exhibit, sample = (e.id for e in book.read().exhibits)
        enter = staticmethod(desk)
        steps = path

        def person(self, code="P-1", role="witness", **options):
            return desk(PERSON, {"code": code, "role": role}, **options)

        def reference(self, code="P-1", kind=FINGERPRINT, **options):
            return desk(REFERENCE, {"kind": kind, "exhibit": self.sample, "person": code,
                                    "authority": "Made-up order 7"}, **options)

        def questioned(self, text="Loop, eight features", item="Mark A", by=EXAMINER,
                       kind=FINGERPRINT, **options):
            return desk(QUESTIONED, timed(by, 9, kind=kind, exhibit=self.exhibit, item=item,
                                          text=text), actor=by, **options)

        def candidates(self, typed="AB-7\nAB-8", **options):
            return desk(CANDIDATES, timed(EXAMINER, 9, questioned=self.item(), source="Made-up system",
                                          held="Made-up registry", candidates=typed), **options)

        def item(self):
            return compare.items(self.lab())[-1].sequence

        def lab(self):
            return lab.Lab(book.log).read()

        def targets(self):
            return [t.key for t in compare.targets(self.lab(), self.item())]

        def show(self, target=None, **options):
            return desk(SHOWN, timed(EXAMINER, 10, questioned=self.item(),
                                     target=target or self.targets()[0]), **options)

        def outcome(self, place=FIRST, said="exclusion", target=None, by=None, reason="", **options):
            by = by or (EXAMINER if place == FIRST else OTHER)
            options.setdefault("actor", by)
            return desk(COMPARISON, timed(by, 11, questioned=self.item(), place=place, outcome=said,
                                          target=target or self.targets()[0], reason=reason), **options)

        def ready(self, first="exclusion", second="exclusion", kind=FINGERPRINT, **options):
            self.person()
            self.reference(kind=kind)
            self.questioned(kind=kind)
            self.show()
            self.outcome(FIRST, first, **options)
            return self.outcome(SECOND, second, **options)

        def covers(self):
            return [e.sequence for e in self.lab().current(COMPARISON)]

        def result(self, covers=None, text=TEXT, **options):
            covers = self.covers() if covers is None else covers
            return desk(RESULT, timed(EXAMINER, 12, exhibit=self.exhibit, text=text, form=None,
                                      covers=covers), **options)

        def approve(self, **options):
            path.accept()
            return path.review(hour=13, **options)

        def release(self):
            return path.release(hour=14)
    return Register()


def page(review):
    """Everything the Lab screen draws about the lab record."""
    return html.unescape(compare_view(review) + labview.results_html(review)
                         + labview.history_html(review) + labview.board_html(review))


def compare_view(review):
    return labview.comparisons_html(review)


# Persons are codes

@pytest.mark.parametrize("code", ["Asha Rao", "", "1. A", "A" * 21, "A_1"])
def test_a_person_is_a_code_and_not_a_name(register, code):
    with pytest.raises(ValueError, match="code"):
        register.person(code)


def test_a_code_is_used_once_and_has_a_role_from_the_list(register):
    register.person("P-1")
    with pytest.raises(ValueError, match="already"):
        register.person("p-1")
    with pytest.raises(ValueError, match="role"):
        register.person("P-2", role="suspect")


def test_the_roles_do_not_say_who_is_at_fault():
    assert not re.search("suspect|accused|culprit|offender|guilty", " ".join(compare.ROLES))


def test_the_comparison_shows_codes_and_no_role(register):
    register.person(role="complainant")
    register.reference()
    register.questioned()
    shown = compare_view(register.show())
    assert "P-1" in shown and "complainant" not in shown


# A reference sample is an exhibit, with an authority

def test_a_reference_needs_an_exhibit_a_registered_code_and_an_authority(register):
    with pytest.raises(ValueError, match="person"):
        register.reference("P-1")
    register.person()
    for change, message in (({"exhibit": 999}, "exhibit"), ({"authority": " "}, "authority"),
                            ({"kind": "iris"}, "kind")):
        with pytest.raises(ValueError, match=message):
            register.enter(REFERENCE, {"kind": FINGERPRINT, "exhibit": register.sample,
                                       "person": "P-1", "authority": "x", **change})


# The first record comes before any reference is shown, and is locked

def test_nothing_is_shown_before_the_questioned_print_is_recorded(register):
    register.person()
    review = register.reference()
    assert not compare.items(review.lab)
    seen = page(review)
    assert compare.HIDDEN in seen and "Made-up order 7" not in seen
    with pytest.raises(ValueError, match="questioned"):
        register.enter(SHOWN, timed(EXAMINER, 10, questioned=1, target="R1"))


def test_a_reference_stays_hidden_until_an_entry_shows_it(register):
    register.person()
    register.reference()
    review = register.questioned()
    assert "Person P-1" not in page(review) and "Made-up order 7" not in page(review)
    review = register.show()
    assert "Person P-1" in page(review) and compare.PLACEHOLDER in page(review)
    with pytest.raises(ValueError, match="already"):
        register.show()


def test_the_first_record_stays_and_a_later_change_is_marked(register):
    register.person()
    register.reference()
    register.questioned("First words")
    review = register.questioned("Before it was shown", corrects=register.item(), why="Typing")
    assert compare.AFTER not in page(review)
    register.show()
    review = register.questioned("Changed later", corrects=register.item(), why="Looked again")
    seen = compare_view(review)
    for words in ("First words", "Before it was shown", "Changed later"):
        assert seen.count(words) == 1
    assert seen.count(compare.AFTER) == 1
    assert seen.index("Before it was shown") < seen.index(compare.AFTER)
    with pytest.raises(ValueError, match="stays as it is"):
        register.enter(QUESTIONED, None, corrects=register.item(), why="x")


def test_a_print_first_recorded_after_a_reference_was_shown_is_marked(register):
    register.person()
    register.reference()
    register.questioned()
    register.show()
    assert compare_view(register.questioned(item="Mark B")).count(compare.AFTER) == 1


@pytest.mark.parametrize("kind", ["reference", "shown", "candidates"])
def test_what_was_shown_cannot_be_changed_or_taken_back(register, kind):
    register.person()
    register.reference()
    register.questioned()
    register.candidates()
    for target in register.targets():
        register.show(target)
    entry = register.lab().current({"reference": REFERENCE, "shown": SHOWN,
                                    "candidates": CANDIDATES}[kind])[0]
    for data in (None, entry.data):
        with pytest.raises(ValueError, match="stays as it is"):
            register.enter(entry.kind, data, corrects=entry.sequence, why="x")


# Candidates from an outside system

@pytest.mark.parametrize("typed", ["AB-7 0.93", "1. AB-7", "AB-7, 1", "AB-7 (rank 1)", "score-9",
                                   "Rank1", "98%", "AB-7\nAB-7", "", "0.93"])
def test_ranks_scores_and_repeats_are_refused(register, typed):
    register.questioned()
    with pytest.raises(ValueError, match="candidates"):
        register.candidates(typed)


def test_the_order_of_a_list_is_shuffled_and_says_so(register, monkeypatch):
    register.questioned()
    monkeypatch.setattr(compare.SHUFFLE, "shuffle", lambda codes: codes.reverse())
    review = register.candidates("AB-7\nAB-8\nAB-9")
    assert review.lab.current(CANDIDATES)[0].data["candidates"] == ["AB-9", "AB-8", "AB-7"]
    seen = page(review)
    for words in ("Made-up system", "Made-up registry", compare.SHUFFLED):
        assert words in seen, words
    assert "AB-9" not in seen  # hidden until an entry shows it


def test_a_list_needs_its_source_and_where_it_is_held(register):
    register.questioned()
    data = timed(EXAMINER, 9, questioned=register.item(), source="a", held="b", candidates="AB-7")
    for name in ("source", "held"):
        with pytest.raises(ValueError, match="list"):
            register.enter(CANDIDATES, {**data, name: ""})


# Outcomes of two examiners, each without the other's

def test_an_outcome_needs_the_reference_to_be_shown_first(register):
    register.person()
    register.reference()
    register.questioned()
    with pytest.raises(ValueError, match="shown"):
        register.outcome()


@pytest.mark.parametrize("said, message", [("maybe", "outcome"), ("possible lead", "outcome"),
                                           ("inconclusive", "reason")])
def test_only_the_listed_outcomes_and_inconclusive_needs_a_reason(register, said, message):
    register.person()
    register.reference()
    register.questioned()
    register.show()
    with pytest.raises(ValueError, match=message):
        register.outcome(said=said)


@pytest.mark.parametrize("place", [FIRST, SECOND])
def test_one_outcome_is_hidden_everywhere_until_the_other_is_saved(register, place):
    register.person()
    register.reference()
    register.questioned()
    register.show()
    review = register.outcome(place, "inconclusive", reason="Smudged <b>edge</b>")
    seen = page(review)
    assert compare.WAITING in seen
    assert "Smudged" not in seen and "inconclusive" not in seen.replace(compare.HELP, "")
    entry, = review.lab.current(COMPARISON)
    with pytest.raises(ValueError) as refused:  # not through a correction or a result either
        register.enter(COMPARISON, entry.data, corrects=entry.sequence, why="x")
    assert "inconclusive" not in str(refused.value)
    with pytest.raises(ValueError, match="covers"):
        register.result([entry.sequence])
    review = register.outcome(SECOND if place == FIRST else FIRST, "exclusion")
    assert "Smudged <b>edge" in page(review) and "<b>edge" not in compare_view(review)


def test_the_two_examiners_have_different_names(register):
    register.person()
    register.reference()
    register.questioned()
    register.show()
    with pytest.raises(ValueError, match="different"):  # who recorded the print is the first one
        register.outcome(SECOND, by=EXAMINER)
    with pytest.raises(ValueError, match="different"):  # nor may that person type it for another
        register.outcome(SECOND, actor=EXAMINER.lower())
    register.outcome(SECOND)
    with pytest.raises(ValueError, match="different"):
        register.outcome(FIRST, by=OTHER)
    with pytest.raises(ValueError, match="already"):
        register.outcome(SECOND)


def test_a_disagreement_is_flagged_and_both_are_kept(register):
    review = register.ready("identification", "exclusion")
    seen = compare_view(review)
    assert "The two outcomes differ" in seen and "Needs explanation" in seen
    assert "Identification" in seen and "Exclusion" in seen
    assert "differ" not in compare_view_of_agreement(register)


def compare_view_of_agreement(register):
    entry = register.lab().current(COMPARISON)[1]
    return compare_view(register.enter(COMPARISON, {**entry.data, "outcome": "identification"},
                                       actor=OTHER, corrects=entry.sequence, why="Looked again"))


def test_an_outcome_changed_after_both_were_shown_is_marked_and_the_first_stays(register):
    register.ready("identification", "exclusion")
    seen = compare_view_of_agreement(register)
    assert compare.CHANGED in seen and "Exclusion" in seen
    with pytest.raises(ValueError, match="stays as it is"):
        register.enter(COMPARISON, None, corrects=register.covers()[0], why="x")


# Results and release

def test_a_result_lists_the_exact_entries_it_covers_and_can_be_released(register):
    register.ready()
    covers = register.covers()
    review = register.result()
    assert register.steps.now().data["covers"] == covers
    assert f"entries {covers[0]}, {covers[1]}" in html.unescape(labview.results_html(review))
    register.approve()
    assert register.release().lab.release_of(register.steps.now())


def test_a_result_without_them_can_be_recorded_but_not_released(register):
    register.ready()
    register.result([])
    register.approve()
    with pytest.raises(ValueError, match="does not list comparison entr"):
        register.release()


def test_an_outcome_changed_after_the_result_stops_the_release(register):
    register.ready()
    register.result()
    register.approve()
    compare_view_of_agreement(register)
    with pytest.raises(ValueError, match="does not list comparison entr"):
        register.release()


def test_every_candidate_needs_both_outcomes_before_a_release(register):
    register.ready()
    register.candidates("AB-7")
    register.result()
    register.approve()
    with pytest.raises(ValueError, match="no outcome of both examiners"):
        register.release()
    target = register.targets()[-1]
    register.show(target)
    for place in (FIRST, SECOND):
        register.outcome(place, "not compared", target)
    register.result(corrects=register.steps.now().sequence, why="Now complete")
    register.steps.review(hour=13)
    assert register.release().lab.release_of(register.steps.now())


def test_a_questioned_print_with_nothing_compared_stops_the_release(register):
    register.questioned()
    register.result([])
    register.approve()
    with pytest.raises(ValueError, match="nothing was compared"):
        register.release()


@pytest.mark.parametrize("place", [FIRST, SECOND])
def test_neither_examiner_can_review(register, place):
    register.ready()
    register.result()
    register.steps.accept()
    by = EXAMINER if place == FIRST else OTHER
    with pytest.raises(ValueError, match="second person"):
        register.steps.review(by=by, actor=by, hour=13)


def test_a_disagreement_needs_a_written_reason_to_approve(register):
    register.ready("identification", "exclusion")
    register.result()
    register.steps.accept()
    with pytest.raises(ValueError, match="the reason"):
        register.steps.review(hour=13)
    register.steps.review(hour=13, reason="Made-up reason")
    review = register.release()
    assert "differ" in labview.results_html(review) and "Made-up reason" in labview.results_html(review)


def test_a_result_covers_only_the_entries_of_its_own_exhibit(register):
    register.ready()
    with pytest.raises(ValueError, match="covers"):
        register.enter(RESULT, timed(EXAMINER, 12, exhibit=register.sample, text=TEXT, form=None,
                                     covers=register.covers()))


# The report

def test_the_report_has_the_outcomes_only_after_a_release(register, build):  # noqa: F811
    register.ready("inconclusive", "inconclusive", reason="Secret smudge")
    register.result()
    register.approve()
    before = html.unescape(whole(build()[0]))
    assert "Secret smudge" not in before and "eight features" not in before
    assert "1 comparison record on this exhibit is not released" in section(build()[0])
    register.release()
    text = html.unescape(section(build()[0]))
    for words in ("Secret smudge", "eight features", "Person P-1", EXAMINER, OTHER, "Made-up order 7",
                  "Mark A", compare.NO_ALGORITHM):
        assert words in text, words


def test_the_report_keeps_the_covered_entries_when_one_is_changed_later(register, build):  # noqa: F811
    register.ready("identification", "exclusion")
    register.result()
    register.approve(reason="Made-up reason")
    register.release()
    compare_view_of_agreement(register)
    text = section(build()[0])
    assert "Exclusion" in text and compare.CHANGED not in text and "Looked again" not in text


def test_a_description_changed_after_the_approval_needs_a_new_review(register):
    register.ready()
    register.result()
    register.approve()
    register.questioned("Changed later", corrects=register.item(), why="Looked again")
    with pytest.raises(ValueError, match="Mark A was changed after the approval"):
        register.release()
    register.steps.review(hour=13)
    assert register.release().lab.release_of(register.steps.now())


@pytest.mark.parametrize("withdrawn", [False, True])
def test_the_report_has_nothing_of_a_description_changed_after_the_release(register, build, withdrawn):  # noqa: F811
    register.ready()
    register.result()
    register.approve()
    register.release()
    register.questioned("Secret words", item="Secret name", corrects=register.item(), why="Secret why")
    if withdrawn:
        register.enter(lab.WITHDRAWAL, timed(REVIEWER, 15, result=register.steps.now().sequence,
                                             reason="Made up"), actor=REVIEWER)
    made = build()[0]
    assert "Secret" not in whole(made) and "Fingerprint comparison: Mark A" in section(made)


def test_the_report_names_the_source_of_a_list_and_that_it_was_shuffled(register, build):  # noqa: F811
    register.questioned()
    register.candidates("AB-7")
    register.show()
    register.outcome()
    register.outcome(SECOND)
    register.result()
    register.approve()
    register.release()
    text = section(build()[0])
    for words in ("Made-up system", "Made-up registry", compare.SHUFFLED, "AB-7"):
        assert words in text, words


def test_typed_text_stays_text(register, build):  # noqa: F811
    register.person()
    register.reference()
    review = register.questioned("<script>x</script>\n  second line", item="<b>Mark")
    assert "<script>x" not in compare_view(review) and "<b>Mark" not in compare_view(review)
    assert "\n  second line" in compare_view(review)


# Faces: a possible lead at most

LEAD = "Investigative lead, not an identification"


def test_a_face_has_a_lead_and_never_an_identification(register):
    assert compare.DISCIPLINES["face"].outcomes == ("possible lead", "exclusion", "inconclusive",
                                                    "not compared")
    register.person()
    register.reference(kind="face")
    register.questioned(kind="face")
    register.show()
    with pytest.raises(ValueError, match="outcome"):
        register.outcome(said="identification")


@pytest.mark.parametrize("said", ["possible lead", "exclusion"])
def test_the_label_stands_beside_every_face_outcome_and_result(register, build, said):  # noqa: F811
    seen = html.unescape(compare_view(register.ready(said, said, kind="face")))
    assert seen.count(LEAD) == 3  # the item and both outcomes
    review = register.result()
    assert LEAD in labview.results_html(review)
    register.approve()
    register.release()
    text = section(build()[0])
    assert text.count(LEAD) >= 3 and "Face comparison" in text and said.capitalize() in text


def test_a_print_does_not_have_the_label_of_a_face(register):
    review = register.ready()
    register.result()
    assert LEAD not in compare_view(review) + labview.results_html(review)


def test_a_face_is_not_compared_with_the_print_of_a_person(register):
    register.person()
    register.reference(kind=FINGERPRINT)
    register.questioned(kind="face")
    assert register.targets() == []
    register.reference(kind="face")
    assert len(register.targets()) == 1


def test_faces_follow_the_same_order_blinding_and_release(register):
    register.ready("possible lead", "exclusion", kind="face")
    assert compare.disagreements(register.lab(), register.covers())
    register.candidates("AB-7")
    register.result()
    register.approve(reason="Made-up reason")
    with pytest.raises(ValueError, match="no outcome of both examiners"):
        register.release()
