"""AI drafts in the lab workflow: marked, never released, and replaced by what the examiner approves."""

import html

import pytest

from caselens import exhibits, lab, labview, labwords, narrative
from caselens.lab import DRAFT, NARRATIVE, RESULT
from fakemodel import DIGEST
from test_exhibits import add, book, folders, log, only  # noqa: F401
from test_forms import dna, reported, typed  # noqa: F401
from test_lab_report import whole
from test_lab_results import EXAMINER, REVIEWER, TEXT, desk, path, timed  # noqa: F401
from test_report_exhibits import build, unprinted  # noqa: F401

WRITTEN = "The kit used was {KIT}. The method used was {METHOD}."
EDITED = "Zebra text: the kit named above was used, and <b>nothing</b> was left out."


@pytest.fixture
def story(typed, path, desk, log):  # noqa: F811
    class Story:
        def state(self):
            return lab.Lab(log).read()

        def blocked(self):
            return lab.blocked(self.state(), exhibits.Exhibits(log).read(), path.now())

        def draft(self, template=WRITTEN, result=None, model="mistral:7b", digest=DIGEST, **options):
            return desk(DRAFT, {"result": result or path.now().sequence, "template": template, "model": model,
                                "digest": digest}, **options)

        def approve(self, text=EDITED, by=EXAMINER, draft=None, approved=True, hour=11, **options):
            version = path.now()
            made = self.state().drafts(version)
            return desk(NARRATIVE, timed(by, hour, result=version.sequence, text=text, approved=approved,
                                         draft=draft or (made[-1].sequence if made else 1)), **options)

    typed(dna(kit="Made-up kit 7"))
    path.accept()
    return Story()


def test_a_draft_is_filled_from_the_record_and_marked(story, path):  # noqa: F811
    review = story.draft()
    draft = story.state().current(DRAFT)[0]
    assert draft.data["text"] == "The kit used was Made-up kit 7. The method used was not recorded."
    assert (draft.data["model"], draft.data["digest"]) == ("mistral:7b", DIGEST)
    assert draft.data["prompt_sha256"] == narrative.PROMPT_SHA256
    assert narrative.MARK in labview.history_html(review) and narrative.MARK in labview.draft_html(draft)
    assert "The kit used was" not in labview.results_html(review)  # it is no part of the result
    assert "did not approve" in labview.results_html(review)


@pytest.mark.parametrize("change, why", [
    ({"template": "The kit was {KIT} and 5 more."}, "number"), ({"template": "The kit was {COLOUR}."}, "not offered"),
    ({"template": "The kit {KIT} matched."}, "result"), ({"template": "The kit was {KIT} says Asha."}, "a name"),
    ({"model": "another:1b"}, "approved local model"), ({"digest": "x"}, "digest")])
def test_a_draft_that_breaks_a_rule_is_not_recorded(story, change, why):
    with pytest.raises(ValueError, match=why):
        story.draft(**change)
    assert story.state().current(DRAFT) == []


def test_a_draft_alone_never_blocks_a_release_and_never_reaches_the_report(story, path, build):  # noqa: F811
    story.draft()
    path.review()
    assert story.blocked() == []
    path.release()
    text = whole(build()[0])
    assert "The kit used was" not in text and "did not approve" in reported(build)


def test_the_release_screen_is_told_only_of_a_draft_that_was_not_approved(story, typed, path):  # noqa: F811
    def said():
        return labwords.left_out(path.now(), story.state())
    assert said() == ""  # no draft was made
    story.draft()
    words = said()
    assert "will not be included" in words and "does not stop the release" in words
    assert "The kit used was" not in words  # the draft itself is not repeated
    story.approve()
    assert said() == ""
    typed(dna(kit="Another kit"), corrects=path.now().sequence, why="Typing mistake")
    assert said() == ""  # a draft belongs to one version, and this one has none


def test_only_an_edited_and_approved_text_is_released_with_the_result(story, path, build):  # noqa: F811
    story.draft()
    for wrong, why in (({"text": story.state().current(DRAFT)[0].data["text"] + "  "}, "Edit it before"),
                       ({"approved": False}, "is approved"), ({"approved": "yes"}, "is approved"),
                       ({"by": REVIEWER}, "only the examiner"), ({"text": " "}, "1 to"),
                       ({"draft": 1}, "choose a draft"), ({"hour": 9}, "before the result")):
        with pytest.raises(ValueError, match=why):
            story.approve(**wrong)
    review = story.approve()
    page = labview.results_html(review)
    assert "Zebra text" in page and "<b>nothing" not in page and DIGEST in page and narrative.EDITED in page
    path.review()
    assert "Zebra text" not in whole(build()[0])
    path.release()
    text = reported(build)
    for words in ("Zebra text", narrative.EDITED, DIGEST, f"Approved by {EXAMINER}"):
        assert words in text, words
    assert "The kit used was" not in html.unescape(whole(build()[0]))


def test_a_narrative_that_the_reviewer_did_not_see_stops_the_release(story, path):  # noqa: F811
    story.draft()
    path.review()
    story.approve()
    assert story.blocked() == [lab.NARRATIVE_NEWER]
    with pytest.raises(ValueError, match="needs a new review"):
        path.release()
    path.review(hour=12)
    assert story.blocked() == []
    entry = story.state().current(NARRATIVE)[0].sequence
    story.approve(text=EDITED + " More.", corrects=entry, why="Added a line")
    assert story.blocked() == [lab.NARRATIVE_NEWER]
    path.review()
    path.enter(NARRATIVE, None, corrects=story.state().current(NARRATIVE)[0].sequence, why="Not needed")
    assert story.blocked() == [lab.NARRATIVE_NEWER]


def test_after_a_release_nothing_can_be_added_changed_or_taken_back(story, path):  # noqa: F811
    story.draft()
    story.approve()
    path.review()
    path.release()
    entry = story.state().current(NARRATIVE)[0].sequence
    for change in (lambda: story.draft(), lambda: story.approve(text="Other"),
                   lambda: story.approve(text="Other", corrects=entry, why="x"),
                   lambda: path.enter(NARRATIVE, None, corrects=entry, why="x")):
        with pytest.raises(ValueError, match="released"):
            change()


def test_a_corrected_result_needs_a_narrative_of_its_own(story, path, typed):  # noqa: F811
    story.draft()
    story.approve()
    first = path.now()
    review = typed(dna(kit="Other kit"), corrects=first.sequence, why="Wrong kit")
    assert "Zebra text" not in labview.results_html(review)
    with pytest.raises(ValueError, match="latest version"):
        story.draft(result=first.sequence)
    with pytest.raises(ValueError, match="choose a draft"):
        story.approve(draft=story.state().current(DRAFT)[0].sequence)
    with pytest.raises(ValueError, match="another version"):
        story.approve(corrects=story.state().current(NARRATIVE)[0].sequence, why="Move it",
                      draft=story.state().current(DRAFT)[0].sequence)


def test_a_draft_stays_as_it_was_made_and_a_version_has_one_narrative(story, path):  # noqa: F811
    story.draft()
    with pytest.raises(ValueError, match="stays as it was made"):
        path.enter(DRAFT, None, corrects=story.state().current(DRAFT)[0].sequence, why="x")
    story.approve()
    with pytest.raises(ValueError, match="Correct that one"):
        story.approve(text="Another text")


def test_whoever_asked_for_a_draft_cannot_review_that_result(story, path):  # noqa: F811
    story.draft(actor="Reviewer Typist")
    with pytest.raises(ValueError, match="second person"):
        path.review(actor="Reviewer Typist")


def test_a_result_without_a_form_has_no_draft(story, desk, path):  # noqa: F811
    desk(RESULT, timed(EXAMINER, 11, exhibit=path.exhibit, text=TEXT))
    with pytest.raises(ValueError, match="examination form"):
        story.draft()
