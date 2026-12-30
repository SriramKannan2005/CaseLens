"""The draft forwarding letter: only recorded fields, "not recorded" for the rest."""

import re

import pytest

from caselens import lab, letter
from caselens.exhibits import OPENED
from caselens.lab import QUESTION, SUBMISSION
from caselens.pdftext import read_pages
from test_exhibits import (add, book, folders, log, only, record, register)  # noqa: F401
from test_lab import desk, question, submission  # noqa: F401
from test_report import Page


@pytest.fixture
def unprinted(monkeypatch):
    monkeypatch.setattr(letter, "make_pdf", lambda html, words: html)


@pytest.fixture
def write(app_db, log, tmp_path, unprinted):  # noqa: F811
    def made(number):
        done = letter.build_letter(app_db, log, tmp_path, number, "Asha")
        return done, Page(done.data)
    return made


def test_it_holds_what_was_recorded_and_says_not_recorded_for_the_rest(desk, book, write):  # noqa: F811
    exhibit = only(book)
    desk(QUESTION, question(exhibit.id))
    sent = desk(SUBMISSION, submission(exhibit.id, laboratory="Example FSL",
                                       enclosures=[lab.ENCLOSURES[0]])).lab.current(SUBMISSION)[0]
    _, page = write(sent.sequence)
    for text in ("DRAFT FORWARDING LETTER", "SIMULATED DATA", "Example FSL", "EX-1",
                 "Black phone, cracked screen", "Hall table", "Antistatic bag", "S-100",
                 "1. Is there blood on it?"):
        assert text in page.text, text
    for label in ("Memo number", "Police station", "Forwarding authority"):
        assert f"{label}: not recorded" in page.text, label
    assert page.text.count("ticked as attached") == 1
    assert "no question recorded" not in page.text


def test_an_exhibit_without_a_question_is_named_as_such(desk, book, write):  # noqa: F811
    sent = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    _, page = write(sent.sequence)
    assert "no question recorded" in page.text


def test_it_names_its_source_and_claims_nothing(desk, book, write):  # noqa: F811
    sent = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    _, page = write(sent.sequence)
    assert "Guidelines for Forwarding Crime Exhibits" in page.text and "pages 13 and 45" in page.text
    assert "Not an official form" in page.text and "No compliance is claimed" in page.text
    assert "Roles are labels. Identity is not verified." in page.text
    assert not re.search(r"\b(guilty|innocen\w+|accused|suspect\w*|tamper\w*)\b", page.text, re.I)


def test_it_gives_the_seal_at_the_time_of_submission(desk, book, write):  # noqa: F811
    record(book, OPENED, at="2026-12-08 10:00", reason="Examined")
    sent = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    assert "S-100" in write(sent.sequence)[1].text


def test_the_draft_is_logged_and_its_hash_is_that_of_the_file(desk, book, write, log):  # noqa: F811
    sent = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    made, _ = write(sent.sequence)
    entry = log.entries()[-1]
    assert (entry.action, entry.actor, entry.file_hash) == ("LETTER", "Asha", made.sha256)


def test_no_letter_for_a_corrected_submission_or_while_a_check_fails(
        desk, book, write, log, tmp_path):  # noqa: F811
    first = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    second = desk(SUBMISSION, submission(only(book).id, memo="M-1"), corrects=first.sequence,
                  why="Memo left out").lab.current(SUBMISSION)[0]
    with pytest.raises(ValueError, match="no such submission"):
        write(first.sequence)
    assert "M-1" in write(second.sequence)[1].text
    before = len(log.entries())
    next((tmp_path / "exhibits").rglob("*.json")).write_bytes(b"{}")
    with pytest.raises(ValueError, match="checks fail"):
        write(second.sequence)
    assert len(log.entries()) == before


def test_typed_text_cannot_become_markup(desk, book, write):  # noqa: F811
    desk(QUESTION, question(only(book).id, text="<img src=x>"))
    sent = desk(SUBMISSION, submission(only(book).id, memo="<b>1</b>")).lab.current(SUBMISSION)[0]
    data = write(sent.sequence)[0].data.decode("utf-8")
    assert "<img" not in data and "<b>1" not in data
    assert "script" not in data


def test_a_real_pdf_shows_draft_and_the_data_label_on_every_page(
        desk, book, app_db, log, tmp_path):  # noqa: F811
    for n in range(12):
        desk(QUESTION, question(only(book).id, text="A long question for the lab. " * 16))
    sent = desk(SUBMISSION, submission(only(book).id)).lab.current(SUBMISSION)[0]
    made = letter.build_letter(app_db, log, tmp_path, sent.sequence, "Asha")
    pages = read_pages(made.data)
    assert len(pages) > 1
    assert all("DRAFT" in p["text"] and "SIMULATED" in p["text"] for p in pages)
