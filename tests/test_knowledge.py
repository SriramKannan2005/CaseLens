"""Approved sources and page-tagged search. The PDFs are made up for these tests."""

import hashlib
import json
import sys
import time

import pytest

from caselens import pdftext
from caselens.custody import KNOWLEDGE_LOG, CustodyLog, TamperError
from caselens.db import connect
from caselens.importer import import_case
from caselens.knowledge import KnowledgeBase, normalise, passages, query_words
from caselens.pdftext import read_pages
from pdfmaker import pdf_bytes

GUIDE = pdf_bytes([
    "Photograph the scene before anything is moved.\nUse a scale in close photographs.",
    "",
    "Package each wet item in paper, never in plastic.\nLabel every package with a number.",
])
DETAILS = dict(document="guide", title="Scene guide", source="Made up", version="1",
               date="2026-01", licence="Test only")


# Reading PDFs

def test_pages_keep_their_number_label_and_text():
    pages = read_pages(pdf_bytes(["First page", "Second\npage"], labels="r"))
    assert [p["label"] for p in pages] == ["i", "ii"]
    assert "First page" in pages[0]["text"] and "Second\npage" in pages[1]["text"]


@pytest.mark.parametrize("data", [b"not a pdf", b"%PDF-1.4\nbroken", b""])
def test_bytes_that_are_not_a_readable_pdf_are_refused(data):
    with pytest.raises(ValueError, match="PDF"):
        read_pages(data)


@pytest.mark.parametrize("limit, value", [("MAX_BYTES", 100), ("MAX_PAGES", 2), ("MAX_CHARS", 40)])
def test_a_pdf_over_a_limit_is_refused(monkeypatch, limit, value):
    monkeypatch.setattr(pdftext, limit, value)
    with pytest.raises(ValueError, match="too large"):
        read_pages(GUIDE)


@pytest.mark.parametrize("code", ["import os; os._exit(1)", "import time; time.sleep(30)"])
def test_a_reader_that_dies_or_hangs_is_a_refused_pdf(monkeypatch, code):
    monkeypatch.setattr(pdftext, "READER", [sys.executable, "-c", code])
    monkeypatch.setattr(pdftext, "TIMEOUT", 2)
    with pytest.raises(ValueError, match="refused"):
        read_pages(GUIDE)


# Text

@pytest.mark.parametrize("text, expected", [
    ("two   spaces\u00a0and\nlines\t", "two spaces and lines"),
    ("evi-\ndence and evi-  \n dence", "evidence and evidence"),
    ("evi\u00addence evi\u2010\ndence", "evidence evidence"),
    ("\ufb01nger o\ufb03ce \ufb02oor sta\ufb00 ba\ufb04e", "finger office floor staff baffle"),
    ("5-\n10 cm", "5- 10 cm"),  # never 510
    ("a well-known 5 - 10 cm", "a well-known 5 - 10 cm"),
    ("10\u00b2 and \u00bd", "10\u00b2 and \u00bd"),  # meaning would change, so left alone
])
def test_normalising(text, expected):
    assert normalise(text) == expected


def test_a_word_split_twice_is_joined():
    assert normalise("in-\nvesti-\ngation") == "investigation"


def test_a_very_long_run_of_letters_does_not_slow_it_down():
    started = time.perf_counter()
    normalise("a" * 40_000)
    assert time.perf_counter() - started < 0.5


@pytest.mark.parametrize("labels", ["D /P (" + "x" * 60 + ")", "D /P (" + "x" * 100_000 + ")"])
def test_overlong_printed_page_labels_are_ignored(labels):
    pages = read_pages(pdf_bytes(["one", "two"], labels=labels))
    assert [p["label"] for p in pages] == ["1", "2"]


def test_the_reader_output_is_limited(monkeypatch):
    monkeypatch.setattr(pdftext, "MAX_OUTPUT", 20)
    with pytest.raises(ValueError, match="too large"):
        read_pages(GUIDE)


def test_passages_overlap_cover_every_word_and_keep_the_original_text():
    text = "\n".join(f"w{n}" for n in range(400))
    parts = passages(text)
    assert len(parts) > 2 and all(part in text for part in parts)
    assert {w for part in parts for w in part.split()} == set(text.split())
    assert parts[0].split()[-1] in parts[1].split()
    assert passages("short text") == ["short text"] and passages("  ") == []


# Approval

@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def base(log, tmp_path):
    folder = tmp_path / "sources"
    folder.mkdir()
    (folder / "guide.pdf").write_bytes(GUIDE)
    return KnowledgeBase(log, folder)


def approve(base, name="guide.pdf", **changes):
    digest = hashlib.sha256((base.folder / name).read_bytes()).hexdigest()
    return base.approve(name, digest, "owner", **{**DETAILS, **changes})


def test_nothing_is_searchable_until_it_is_approved(base, log):
    assert [p.file for p in base.pending()] == ["guide.pdf"]
    assert base.search("photograph scene").results == []
    preview = base.preview("guide.pdf")
    assert (preview.pages, preview.without_text) == (3, [2])
    assert log.entries() == []
    approve(base)
    assert base.pending() == []
    found = base.search("photograph scene").results
    assert [(r.document.document, r.page) for r in found] == [("guide", 1)]


def test_an_approval_is_logged_with_a_hash_that_covers_every_detail(base, log):
    approve(base)
    entry = log.entries()[-1]
    record = (base.folder / entry.file_path).read_bytes()
    assert entry.action == "KB_APPROVE" and entry.actor == "owner"
    assert entry.file_hash == hashlib.sha256(record).hexdigest()
    kept = json.loads(record)
    assert kept["sha256"] == hashlib.sha256(GUIDE).hexdigest()
    assert {k: kept[k] for k in DETAILS} == DETAILS and kept["without_text"] == [2]


def test_only_the_file_that_was_previewed_can_be_approved(base, log):
    with pytest.raises(ValueError, match="changed"):
        base.approve("guide.pdf", "0" * 64, "owner", **DETAILS)
    assert log.entries() == [] and base.documents() == []


@pytest.mark.parametrize("change, word", [
    ({"document": "a b"}, "document"), ({"document": ""}, "document"),
    ({"title": " "}, "title"), ({"source": ""}, "source"), ({"licence": ""}, "licence"),
    ({"version": ""}, "version"), ({"version": "1\u202e"}, "version"),
    ({"title": "x" * 301}, "title"),
    ({"date": "last year"}, "date"), ({"date": "2026-13"}, "date"), ({"date": "2026-02-30"}, "date"),
])
def test_missing_or_bad_details_are_refused(base, log, change, word):
    with pytest.raises(ValueError, match=word):
        approve(base, **change)
    assert log.entries() == []


@pytest.mark.parametrize("name", ["../guide.pdf", "approved/x.pdf", "guide.txt", "C:/x.pdf"])
def test_only_pdfs_directly_in_the_sources_folder_can_be_read(base, tmp_path, name):
    (tmp_path / "guide.pdf").write_bytes(GUIDE)
    with pytest.raises(ValueError):
        base.preview(name)


def test_a_file_recorded_as_case_evidence_is_never_indexed(base, settings, tmp_path, case_id):
    conn = connect(settings, settings.test_database)
    try:
        data = pdf_bytes([f"Evidence of {case_id}"])
        (base.folder / "e.pdf").write_bytes(data)
        CustodyLog(conn, case_id[:-1] + "x", tmp_path / "other").append(
            "analyst", "INGEST", "e.pdf", hashlib.sha256(data).hexdigest())
    finally:
        conn.close()
    with pytest.raises(ValueError, match="case evidence"):
        approve(base, "e.pdf")


def test_a_pdf_with_no_text_at_all_is_refused(base):
    (base.folder / "scan.pdf").write_bytes(pdf_bytes(["", ""]))
    with pytest.raises(ValueError, match="no text"):
        approve(base, "scan.pdf")


def test_nothing_is_approved_when_the_log_refuses(base, log, monkeypatch):
    def refuse(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(log, "append", refuse)
    with pytest.raises(OSError):
        approve(base)
    assert base.documents() == [] and base.search("photograph").results == []


# Versions

NEW = pdf_bytes(["Photograph the scene twice before anything is moved."])


def test_a_new_version_replaces_the_old_in_search_and_the_old_is_kept(base):
    approve(base)
    (base.folder / "guide.pdf").write_bytes(NEW)  # the same name, new contents
    assert [p.file for p in base.pending()] == ["guide.pdf"]
    approve(base, version="2")
    old, new = base.documents()
    assert (old.version, old.status) == ("1", "superseded")
    assert (new.version, new.status) == ("2", "current")
    assert old.problem is None and base.kept_pdf(old).read_bytes() == GUIDE
    assert [r.document.version for r in base.search("photograph scene").results] == ["2"]
    assert base.search("plastic").results == []  # only in the old version


def test_a_repeated_version_name_or_file_is_refused(base):
    approve(base)
    with pytest.raises(ValueError, match="already approved"):
        approve(base, version="2")
    (base.folder / "new.pdf").write_bytes(NEW)
    with pytest.raises(ValueError, match="version"):
        approve(base, "new.pdf")


# Damage

@pytest.mark.parametrize("suffix", [".pdf", ".text.json", ".record.guide.json"])
@pytest.mark.parametrize("remove", [True, False])
def test_a_changed_or_missing_file_takes_its_document_out_of_search(base, suffix, remove):
    approve(base)
    (base.folder / "new.pdf").write_bytes(NEW)
    approve(base, "new.pdf", document="other")
    digest = hashlib.sha256(GUIDE).hexdigest()
    path = base.folder / "approved" / f"{digest}{suffix}"
    if remove:
        path.unlink()
    else:
        path.write_bytes(path.read_bytes() + b" ")
    found = base.search("photograph scene")
    assert [r.document.document for r in found.results] == ["other"]
    assert len(found.not_searched) == 1 and found.not_searched[0].problem


def test_a_damaged_newest_version_does_not_bring_the_old_one_back(base):
    approve(base)
    (base.folder / "new.pdf").write_bytes(NEW)
    approve(base, "new.pdf", version="2")
    for path in (base.folder / "approved").glob(hashlib.sha256(NEW).hexdigest() + "*"):
        path.unlink()
    assert base.search("photograph scene").results == []


def test_a_damaged_log_stops_everything(base, log):
    approve(base)
    log.anchor_path.unlink()
    for action in (base.documents, base.pending, lambda: base.search("photograph")):
        with pytest.raises(TamperError):
            action()


def test_a_case_cannot_use_the_knowledge_base_log(app_db, settings, tmp_path):
    conn = connect(settings, settings.test_database)
    try:
        for name in (KNOWLEDGE_LOG, KNOWLEDGE_LOG.upper()):
            with pytest.raises(ValueError, match="reserved"):
                import_case(app_db, CustodyLog(conn, name, tmp_path), tmp_path, "analyst")
    finally:
        conn.close()


# Search

def test_a_result_shows_the_document_page_label_and_original_passage(base):
    approve(base)
    result = base.search("Which items go in paper?").results[0]
    assert (result.page, result.label) == (3, "3")
    assert "Package each wet item in paper, never in plastic." in result.passage


def test_word_forms_match_and_a_page_appears_once(base):
    (base.folder / "long.pdf").write_bytes(pdf_bytes(["\n".join(["swab the handle"] * 45)]))
    approve(base, "long.pdf")
    assert len(base.search("swabbing handles").results) == 1


def test_a_word_split_at_a_line_end_is_found_whole_and_in_parts(base):
    (base.folder / "h.pdf").write_bytes(pdf_bytes(["collect trace evi-\ndence with care"]))
    approve(base, "h.pdf")
    for question in ("evidence", "evi-dence"):
        assert len(base.search(question).results) == 1


@pytest.mark.parametrize("question", [
    'photograph" OR "plastic', "photograph AND plastic", "photograph NOT scene", "photograph*",
    "NEAR(photograph plastic)", "body:photograph", "(photograph", '"', "'; DROP TABLE x; --",
    "photograph ^scene + -", "{a b}: photograph", "\x00photograph"])
def test_operators_and_quotes_are_plain_words(base, question):
    approve(base)
    pages = {r.page for r in base.search(question).results}
    expected = set()
    if "photograph" in question:
        expected.add(1)
    if "plastic" in question:
        expected.add(3)
    assert pages == expected


def test_query_words_drop_common_words_repeats_and_operators():
    assert query_words('What is the "scale" OR scale, NOT Tape?') == ["scale", "tape"]


@pytest.mark.parametrize("question", ["", "   ", "???", "what is the"])
def test_a_question_with_nothing_to_search_for_finds_nothing(base, question):
    approve(base)
    assert base.search(question).results == []


def test_an_overlong_question_is_refused(base):
    with pytest.raises(ValueError, match="too long"):
        base.search("word " * 500)
