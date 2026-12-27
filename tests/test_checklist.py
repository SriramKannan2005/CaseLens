"""Checklist items: written by a person, confirmed by a person against the page."""

import hashlib
import json

import pytest

from caselens import checklist
from caselens.checklist import (ANY, CASE_TYPES, DEVICE_TYPES, INCOMPLETE, NONE_VERIFIED,
                                Checklist, format_checklist)
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.knowledge import KnowledgeBase
from pdfmaker import pdf_bytes

PHOTO = "Photograph the scene before anything is moved or touched by anyone."
PAPER = "Package each wet item in paper, never in plastic, and label it."


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


def approve(base, pages, version):
    data = pdf_bytes(pages)
    (base.folder / "guide.pdf").write_bytes(data)
    base.approve("guide.pdf", hashlib.sha256(data).hexdigest(), "owner", document="guide",
                 title="Scene guide", source="Made up", version=version, date="2026",
                 licence="Test")


@pytest.fixture
def book(log, tmp_path):
    (tmp_path / "sources").mkdir()
    base = KnowledgeBase(log, tmp_path / "sources")
    approve(base, [PHOTO, PAPER], "1")
    return Checklist(base, tmp_path / "kb")


def add(book, **changes):
    return book.add(**{**dict(text="Use paper for wet things", document="guide", page=2,
                              quote=PAPER, case_type="Theft or burglary", device_type="any",
                              actor="Asha"), **changes})


def current(book):
    return next(d for d in book.base.documents() if d.status == "current").sha256


def confirm(book, item, page=2, quote=PAPER, sha256=None, actor="Ravi"):
    book.confirm(item, page, quote, sha256 or current(book), actor)


def only(book):
    item, = book.read().items
    return item


# Adding

def test_a_new_item_is_unverified_and_keeps_its_types(book, log):
    identifier = add(book)
    item = only(book)
    assert (item.id, item.verified, item.why) == (identifier, False, "not confirmed yet")
    assert (item.text, item.page, item.quote) == ("Use paper for wet things", 2, PAPER)
    assert (item.case_type, item.device_type) == ("theft or burglary", "any")  # capitals do not matter
    assert (item.added_by, item.confirmed_by) == ("Asha", None)
    assert log.entries()[-1].action == "KB_ITEM_ADD"


@pytest.mark.parametrize("change, word", [
    ({"text": " "}, "item"), ({"text": "x" * 501}, "item"), ({"text": "a\u202eb"}, "item"),
    ({"case_type": ""}, "case type"), ({"device_type": " "}, "device type"),
    ({"device_type": "x" * 65}, "device type"),
    ({"case_type": "burglary"}, "case type"), ({"device_type": "mobile"}, "device type"), ({"actor": ""}, "name"),
    ({"document": "other"}, "not an approved"), ({"page": 3}, "no page"), ({"page": 0}, "no page"),
    ({"page": 1}, "not on page 1"),
    ({"quote": "Package each wet item in plastic, never in paper."}, "not on page 2"),
    ({"quote": "wet item in paper, never in plastic"}, "8 words"),
])
def test_a_bad_item_is_refused(book, log, change, word):
    count = len(log.entries())
    with pytest.raises(ValueError, match=word):
        add(book, **change)
    assert len(log.entries()) == count and book.read().items == []


def test_the_same_item_cannot_be_added_twice(book):
    add(book)
    with pytest.raises(ValueError, match="already"):
        add(book, case_type="THEFT OR BURGLARY ")
    add(book, case_type="assault")
    assert len(book.read().items) == 2


# Confirming

def test_confirming_records_who_when_and_what_was_shown(book, log):
    identifier = add(book)
    confirm(book, identifier)
    item, entry = only(book), log.entries()[-1]
    assert item.verified and item.why == ""
    assert (item.confirmed_by, item.confirmed_at) == ("Ravi", entry.timestamp)
    assert (entry.action, entry.actor) == ("KB_ITEM_CONFIRM", "Ravi")
    kept = json.loads((book.folder / entry.file_path).read_bytes())
    assert kept["item"] == identifier and kept["text"] == "Use paper for wet things"
    assert (kept["page"], kept["quote"]) == (2, PAPER)
    assert kept["document_sha256"] == current(book)


@pytest.mark.parametrize("change, word", [
    ({"page": 1}, "not on page 1"), ({"quote": PAPER.replace("never", "always")}, "not on page"),
    ({"quote": "Package each wet item"}, "8 words"), ({"actor": " "}, "name"),
    ({"sha256": "0" * 64}, "changed"), ({"item": "f" * 16}, "no such item")])
def test_an_item_is_not_confirmed_when_the_check_fails(book, change, word):
    identifier = add(book)
    with pytest.raises(ValueError, match=word):
        confirm(book, **{"item": identifier, **change})
    assert not only(book).verified


def test_a_verified_item_is_not_confirmed_again(book):
    identifier = add(book)
    confirm(book, identifier)
    with pytest.raises(ValueError, match="already"):
        confirm(book, identifier)


# Fixed lists

def test_the_lists_are_the_approved_ones():
    assert CASE_TYPES == ("road incident", "theft or burglary", "assault", "online fraud",
                          "unauthorised access", "data theft or leak", "other")
    assert DEVICE_TYPES == ("mobile phone", "computer", "storage device",
                            "camera or video recorder", "vehicle unit or dashcam",
                            "network device", "online or cloud account", "other")
    assert ANY == "any"


@pytest.mark.parametrize("name, old", [("CASE_TYPES", "burglary"), ("DEVICE_TYPES", "mobile")])
def test_an_item_from_before_the_lists_is_unverified_and_not_guessed(
        book, log, monkeypatch, name, old):
    field = {"CASE_TYPES": "case_type", "DEVICE_TYPES": "device_type"}[name]
    with monkeypatch.context() as before:
        before.setattr(checklist, name, (old,) + getattr(checklist, name))
        identifier = add(book, **{field: old})
        confirm(book, identifier)
        assert only(book).verified
    count, item = len(log.entries()), only(book)
    assert not item.verified and "is not on the list" in item.why and old in item.why
    assert getattr(item, field) == old  # kept as it was written
    with pytest.raises(ValueError, match="is not on the list"):
        confirm(book, identifier)
    assert len(log.entries()) == count and NONE_VERIFIED in format_checklist([item])
    book.withdraw(identifier, "Ravi")
    assert book.read().items == []


# New versions

def test_a_new_version_makes_its_items_unverified_until_checked_again(book):
    identifier = add(book)
    confirm(book, identifier)
    old = current(book)
    approve(book.base, ["A new first page about something else entirely.", PHOTO, PAPER], "2")
    item = only(book)
    assert not item.verified and "version 2" in item.why
    with pytest.raises(ValueError, match="changed"):  # it was looking at version 1
        confirm(book, identifier, sha256=old)
    with pytest.raises(ValueError, match="not on page 2"):  # it has moved to page 3
        confirm(book, identifier)
    confirm(book, identifier, page=3)
    item = only(book)
    assert item.verified and (item.page, item.version) == (3, "2")


def test_a_confirmation_does_not_reach_items_of_another_document(book):
    identifier = add(book)
    confirm(book, identifier)
    data = pdf_bytes(["Something else."])
    (book.base.folder / "b.pdf").write_bytes(data)
    book.base.approve("b.pdf", hashlib.sha256(data).hexdigest(), "o", document="other",
                      title="t", source="s", version="1", date="2026", licence="l")
    assert only(book).verified


# Withdrawing

def test_a_withdrawn_item_is_gone_from_the_list_but_kept_in_the_log(book, log):
    identifier = add(book)
    confirm(book, identifier)
    book.withdraw(identifier, "Ravi")
    assert book.read().items == [] and log.entries()[-1].action == "KB_ITEM_WITHDRAW"
    with pytest.raises(ValueError, match="no such item"):
        confirm(book, identifier)
    assert add(book) != identifier  # it can be written again


# Damage

def damage(book, log, action):
    entry = [e for e in log.entries() if e.action == action][-1]
    path = book.folder / entry.file_path
    path.write_bytes(path.read_bytes().replace(b"paper", b"PAPER") + b" ")


def test_a_damaged_item_is_reported_and_not_shown(book, log):
    confirm(book, add(book))
    damage(book, log, "KB_ITEM_ADD")
    state = book.read()
    assert state.items == [] and len(state.problems) == 1


def test_a_damaged_confirmation_leaves_the_item_unverified(book, log):
    confirm(book, add(book))
    damage(book, log, "KB_ITEM_CONFIRM")
    state = book.read()
    assert not state.items[0].verified and len(state.problems) == 1


def test_a_damaged_withdrawal_does_not_bring_the_item_back(book, log):
    book.withdraw(add(book), "Ravi")
    damage(book, log, "KB_ITEM_WITHDRAW")
    assert book.read().items == []


def test_a_damaged_document_makes_its_items_unverified(book):
    confirm(book, add(book))
    book.base.kept_pdf(book.base.documents()[0]).write_bytes(b"x")
    item = only(book)
    assert not item.verified and "failed its check" in item.why


def test_a_damaged_log_stops_the_checklist(book, log):
    add(book)
    log.anchor_path.unlink()
    with pytest.raises(TamperError):
        book.read()


# Showing

def test_an_empty_list_says_so_and_never_looks_like_nothing_to_do(book):
    assert NONE_VERIFIED == "no verified checklist items"
    add(book)  # unverified items do not count
    text = format_checklist(book.read().items)
    assert NONE_VERIFIED in text and "does not mean that there is nothing to do" in text
    assert INCOMPLETE in text and "may be incomplete" in INCOMPLETE
    assert "Use paper" not in text


def test_verified_items_are_shown_with_source_and_the_incomplete_warning(book):
    confirm(book, add(book))
    text = format_checklist(book.read().items)
    assert NONE_VERIFIED not in text and INCOMPLETE in text
    for part in ("Use paper for wet things", PAPER, "Scene guide, version 1, page 2",
                 "case type: theft or burglary", "device type: any", "confirmed by Ravi", "UTC"):
        assert part in text
