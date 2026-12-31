"""The AI draft of a narrative: what the model is told, what is refused, and what fills the gaps."""

import json

import pytest

from caselens import forms, narrative
from caselens.ollama import BadReply, Unavailable
from fakemodel import DIGEST, FakeModel

DNA = forms.definition("dna")
GOOD = ("The item was taken from {EXHIBIT} and examined by {EXAMINER} on {EXAMINED_AT}. The sample was {SAMPLE}."
        " The method used was {METHOD}. The kit used was {KIT}.")


class Version:
    def __init__(self, **values):
        self.data = {"form": forms.filled("dna", values), "by": "Examiner One", "at": "2027-01-05T10:00",
                     "zone": "UTC", "text": "SECRET CONCLUSION"}


def test_a_plain_draft_with_known_gaps_is_accepted():
    assert narrative.refused(GOOD, DNA) == ""


@pytest.mark.parametrize("bad, why", [
    ("The sample was {SAMPLE} and weighed 5 grams.", "number"),
    ("The sample was {SAMPLE} and weighed \u0665 grams.", "character"),
    ("The sample was {SAMPLE} and weighed \uff15 grams.", "number"),
    ("The sample {SAMPLE} was run twice.", "number"),
    ("The sample {SAMPLE} was one of several.", "number"),
    ("The sample was {SAMPLE} in {COLOUR}.", "not offered"),
    ("The sample was {sample}.", "no gap"),
    ("The sample was {SAMPLE} and {kit}.", "not written as asked"),
    ("The sample was {SAMPLE", "no gap"),
    ("The sample was {SAMPLE} and [KIT].", "not written as asked"),
    ("The sample {SAMPLE} matched the reference.", "result"),
    ("The sample {SAMPLE} was a match.", "result"),
    ("No contamination was seen in {SAMPLE}.", "result"),
    ("The controls for {SAMPLE} passed.", "result"),
    ("The sample {SAMPLE} came from the suspect.", "result"),
    ("The sample {SAMPLE} identified a person.", "result"),
    ("The sample {SAMPLE} m\u200batched the reference.", "character"),
    ("The sample {SAMPLE} \u043catched the reference.", "character"),  # a Cyrillic letter
    ("The sample {SAMPLE} was taken by Ravi.", "name"),
    ("The sample {SAMPLE} was sent to EX.", "name"),
    ("The sample was taken.", "no gap"),
    ("The sample was {SAMPLE}. A write blocker was employed.", "sentence without a gap"),  # the real model did this
    ("The sample was {SAMPLE} and the network was isolated.", "result"),  # and this
    ("The entry for the control was {POSITIVE}.", "not offered"),
    ("", "empty"),
    ("{SAMPLE} " * 2000, "too long")])
def test_what_is_not_in_the_record_is_refused(bad, why):
    assert why in narrative.refused(bad, DNA)


def test_every_form_can_be_drafted_about():
    for discipline in forms.supported():
        form = forms.definition(discipline)
        text = " ".join(f"The entry was {{{slot}}}." for slot in narrative.slots(form))
        assert narrative.refused(text, form) == ""


def test_controls_hashes_that_agree_and_results_are_not_offered_to_the_model():
    left = {i: {f["name"] for f in forms.definition(i)["fields"]
                if f["name"].upper() not in narrative.slots(forms.definition(i))} for i in forms.supported()}
    assert left == {"dna": {"blank", "positive", "negative", "profile"}, "fingerprint": {"suitability"},
                    "digital": {"hashes", "isolation"}}


def test_the_model_is_never_sent_what_was_recorded():
    model = FakeModel({"text": GOOD})
    text, name, digest = narrative.ask(model, DNA)
    assert (text, name, digest) == (GOOD, "mistral:7b", DIGEST)
    sent = " ".join(model.asked[0])
    assert "{SAMPLE}" in sent and "Sample tested" in sent
    said = Version(sample="Secret swab 9")
    assert not any(v in sent for v in ("Secret swab", "Examiner One", "SECRET CONCLUSION", "2027"))
    assert "Secret swab 9" in narrative.fill(text, narrative.recorded(said, "EX-1"))


def test_the_gaps_are_filled_from_the_record_and_say_what_is_not_recorded():
    made = narrative.fill(GOOD, narrative.recorded(Version(sample="Swab {KIT}"), "EX-1"))
    assert "taken from EX-1 and examined by Examiner One on 2027-01-05 10:00 UTC" in made
    assert "The sample was Swab {KIT}." in made  # typed text is never filled in again
    assert f"The method used was {forms.NOT_RECORDED}." in made
    assert "SECRET CONCLUSION" not in made


@pytest.mark.parametrize("reply", ["no json", {"words": "x"}, {"text": 5}, ["text"]])
def test_a_reply_in_another_form_is_refused(reply):
    with pytest.raises(BadReply, match="form asked for"):
        narrative.ask(FakeModel(reply), DNA)


def test_a_refused_draft_says_why_and_is_never_returned():
    with pytest.raises(BadReply, match="refused: it has a word that could state a result: matched"):
        narrative.ask(FakeModel({"text": "The sample {SAMPLE} matched."}), DNA)


def test_a_refused_text_is_asked_for_again_with_the_reason_and_only_a_few_times():
    replies = ["The sample {SAMPLE} matched.", GOOD]
    model = FakeModel(lambda user: {"text": replies.pop(0)})
    assert narrative.ask(model, DNA)[0] == GOOD
    assert "matched" not in model.asked[0][1] and "could state a result: matched" in model.asked[1][1]
    stubborn = FakeModel({"text": "The sample {SAMPLE} matched."})
    with pytest.raises(BadReply, match="refused"):
        narrative.ask(stubborn, DNA)
    assert len(stubborn.asked) == narrative.TRIES


def test_a_model_that_changes_or_is_off_gives_no_draft():
    with pytest.raises(Unavailable, match="changed"):
        narrative.ask(FakeModel({"text": GOOD}, digests=["a", "b"]), DNA)
    with pytest.raises(Unavailable):
        narrative.ask(FakeModel(lambda _: (_ for _ in ()).throw(Unavailable("off"))), DNA)


def test_the_prompt_is_the_one_whose_hash_is_logged():
    import hashlib
    assert narrative.PROMPT_SHA256 == hashlib.sha256(
        (narrative.SYSTEM + json.dumps(narrative.FORM)).encode("utf-8")).hexdigest()
