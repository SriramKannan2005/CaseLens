"""Procedure help on a form: fixed questions, approved documents only, a page and a checked quote."""

import json

import pytest

from caselens import answers, forms, procedures
from caselens.knowledge import KnowledgeBase
from fakemodel import FakeModel, quoting
from pdfmaker import pdf_bytes
from test_answers import log  # noqa: F401  (a fixture)

BLANK = "The reagent blank is carried through every step beside the samples of its batch."
OTHER = "Write the name of the typing test kit in the record of the examination."
DNA = forms.definition("dna")
FIELD = "Extraction blank (reagent blank)"


@pytest.fixture
def base(log, tmp_path):  # noqa: F811
    folder = tmp_path / "sources"
    folder.mkdir()
    (folder / "guide.pdf").write_bytes(pdf_bytes([BLANK, OTHER]))
    return KnowledgeBase(log, folder)


def approve(base):
    base.approve("guide.pdf", base.preview("guide.pdf").sha256, "owner", document="guide", title="Example guide",
                 source="Example", version="1", date="2026", licence="Example")


def test_nothing_is_found_before_a_document_is_approved(base):
    assert procedures.find(base, DNA, FIELD).results == []
    model = FakeModel(quoting((1, BLANK)))
    made = answers.make_answer(base, model, procedures.question(DNA, FIELD), procedures.find(base, DNA, FIELD))
    assert made.quotes == [] and answers.NOT_FOUND in answers.format_answer(made)


def test_help_is_a_quote_with_its_page_or_not_found(base):
    approve(base)
    found = procedures.find(base, DNA, FIELD)
    asked = procedures.question(DNA, FIELD)
    made = answers.make_answer(base, FakeModel(quoting((1, BLANK))), asked, found)
    assert [(q.text, q.result.page) for q in made.quotes] == [(BLANK, 1)]
    invented = answers.make_answer(base, FakeModel(quoting((1, "The blank may be left out whenever the batch is small enough."))),
                                   asked, found)
    assert invented.quotes == [] and answers.NOT_FOUND in answers.format_answer(invented)


def test_the_question_is_the_same_in_every_case_and_takes_no_typed_text(base):
    for discipline in forms.supported():
        form = forms.definition(discipline)
        for label in procedures.topics(form):
            assert label in procedures.question(form, label)
    for wrong in ("Officer A took the swab", "", "blank"):
        with pytest.raises(ValueError, match="choose a field"):
            procedures.question(DNA, wrong)
        with pytest.raises(ValueError, match="choose a field"):
            procedures.find(base, DNA, wrong)


def test_a_form_kept_in_a_case_cannot_bring_in_words_of_its_own(base):
    changed = json.loads(json.dumps(DNA))
    changed["fields"][0]["label"] = "Swab from Officer A"
    with pytest.raises(ValueError, match="choose a field"):
        procedures.question(changed, "Swab from Officer A")
