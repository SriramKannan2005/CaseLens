"""Exhibits in the report: their history, every flag, and what was said about each flag.

As in test_report.py, these read the page that would be printed. The last test makes a real PDF.
"""

import re

import pytest

from caselens import exhibitdemo, exhibits, report
from caselens.custodychecks import MEANING, check
from caselens.exhibits import HANDED_OVER, RECEIVED
from caselens.importer import import_case
from caselens.pdftext import read_pages
from ownclip import write_own_case
from test_exhibits import (add, book, explain, flagged, folders, log, only, record,  # noqa: F401
                           register, retire)
from test_report import Page


@pytest.fixture
def unprinted(monkeypatch):
    monkeypatch.setattr(report, "make_pdf", lambda html, words: html)


@pytest.fixture
def build(app_db, log, tmp_path, unprinted):  # noqa: F811
    def made():
        done = report.build_report(app_db, log, tmp_path, "analyst")
        return done, Page(done.data)
    return made


@pytest.fixture
def demo(app_db, log, tmp_path):  # noqa: F811
    exhibitdemo.add_exhibits(app_db, log, tmp_path)
    return exhibits.Exhibits(log).read().exhibits


def part(made):
    """The exhibits section on its own."""
    return made.data.decode("utf-8").split("<h2>Exhibits</h2>")[1].split("<h2>")[0]


def test_a_case_with_only_exhibits_has_a_report(build, demo, log):
    made, page = build()
    assert made.passed and made.recorded and log.entries()[-1].file_hash == made.sha256
    assert "NO EVIDENCE IMPORTED" in page.text and "CHECKS FAILED" not in page.text
    assert "SIMULATED DATA" in page.text
    assert page.headings == ["Summary", "Exhibits", "Scene record", "Files", "Custody log",
                             "Limits"]


def test_the_verdict_names_what_passed_and_the_flags_still_open(build, demo):
    made, page = build()
    waiting = sum(not e.explained(f) for e in demo for f in check(e))
    verdict = re.search(r'<p class="verdict">(.*?)</p>',
                        made.data.decode("utf-8").split("<h2>Summary</h2>")[1])[1]
    assert waiting == 9
    assert verdict == ("NO EVIDENCE IMPORTED. FILES AND CUSTODY LOG PASSED."
                       " 9 FLAGS NEED EXPLANATION."
                       " 5 OF 9 HANDOVERS WITHOUT RECEIVER CONFIRMATION")
    assert "ALL CHECKS" not in page.text


def test_every_exhibit_is_there_with_every_entry_corrections_included(build, demo):
    _, page = build()
    for exhibit in demo:
        for value in (exhibit.number, exhibit.description, exhibit.place, exhibit.packaging):
            assert any(value in w for w in page.words)
        for event in exhibit.events:
            assert str(event.sequence) in page.words
    # The misread number and its correction are both visible, and each names the other.
    wrong = next(e for e in demo[0].events if e.seal == "S-1010")
    right = demo[0].corrected_by(wrong)
    assert "S-1010" in page.words
    assert f"corrected by entry {right.sequence}" in page.text
    assert f"corrects entry {wrong.sequence}: Seal number misread" in page.text


def test_every_flag_is_there_with_its_entries_and_its_question(build, demo):
    _, page = build()
    flags = [f for e in demo for f in check(e)]
    assert flags and MEANING in page.text
    for flag in flags:
        assert flag.text in page.text and flag.ask in page.text
        assert ", ".join(map(str, flag.events)) in page.text
    explained = [f for e in demo for f in check(e) if e.explained(f)]
    assert len(explained) == 1
    assert sum(w == "EXPLANATION RECORDED" for w in page.words) == 1
    assert sum(w == "NEEDS EXPLANATION" for w in page.words) == len(flags) - 1
    assert "tamper" not in part(build()[0]).lower()


def test_an_exhibit_without_flags_says_what_that_does_not_mean(build, demo):
    made, page = build()
    assert not check(demo[0])
    assert "No flags. The entries agree with each other. That does not show that they are true or" \
           " complete." in page.text


def test_an_explained_flag_stays_and_names_who_said_what_and_when(build, book):  # noqa: F811
    flag = flagged(book)
    explain(book, flag, "The label was smudged", "Ravi")
    said = only(book).explanations[0]
    _, page = build()
    assert flag.text in page.text and "EXPLANATION RECORDED" in page.words
    assert "The label was smudged" in page.text
    assert f"by Ravi, {said.entered:%Y-%m-%d %H:%M:%S} UTC, entry {said.sequence}" in page.text
    assert "own words, not checked" in page.text


def test_an_explanation_of_a_flag_that_changed_is_still_listed(build, book):  # noqa: F811
    record(book, HANDED_OVER, receiver="Officer B", seal="S-999")
    seal = next(f for f in check(only(book)) if "S-999" in f.text)
    explain(book, seal, "Read in poor light")
    handover = only(book).events[-1].sequence
    record(book, HANDED_OVER, receiver="Officer B", seal="S-998", corrects=handover, why="Misread")
    assert not any(only(book).explained(f) for f in check(only(book)))
    _, page = build()
    assert "Read in poor light" in page.text
    assert "The record has changed since, and that flag is no longer shown." in page.text
    assert "EXPLANATION RECORDED" not in page.words


def test_an_unknown_time_is_shown_as_not_known(build, book):  # noqa: F811
    record(book, HANDED_OVER, at=None, receiver="Officer B")
    _, page = build()
    assert "not known" in page.words


def test_an_entry_made_in_error_stays_and_claims_no_time_or_seal(build, book):  # noqa: F811
    record(book, HANDED_OVER, receiver="Officer B")
    wrong = only(book).events[-1].sequence
    record(book, exhibits.MISTAKE, corrects=wrong, why="Wrong exhibit")
    made, page = build()
    assert f"corrects entry {wrong}: Wrong exhibit" in page.text
    row = next(r for r in part(made).split("<tr>") if "entered in error" in r)
    assert "not known" not in row and "not recorded" not in row and "counts now" not in row


def test_a_trip_without_a_limit_shows_its_time_and_no_limit_is_suggested(
        build, book):  # noqa: F811
    record(book, HANDED_OVER, receiver="Lab desk", carrier="Driver D")
    record(book, RECEIVED, at="2026-12-07 11:45", receiver="Lab desk", at_lab=True)
    _, page = build()
    assert "Time in transit: 45 min. No transit limit is set, so the time is not checked." \
        in page.text
    assert "No lab limit is set, so late arrival is not checked." in page.text


def test_a_replaced_name_is_shown_with_the_one_that_was_entered(build, book):  # noqa: F811
    retire(book, "Officer A", "Officer Ay", why="Typing slip")
    _, page = build()
    assert "Officer A (now Officer Ay)" in page.text and "Typing slip" in page.text


def test_the_summary_counts_exhibits_and_flags(build, demo):
    made, _ = build()
    top = made.data.decode("utf-8").split("<h2>Exhibits</h2>")[0]
    flags = [f for e in demo for f in check(e)]
    assert "<td>Exhibits</td><td>4</td>" in top
    assert f"<td>Exhibit flags</td><td>{len(flags)}</td>" in top
    assert "1 with an explanation recorded" in top


def test_a_changed_exhibit_file_withholds_the_exhibits(build, demo, tmp_path):
    next((tmp_path / "exhibits").rglob("*.json")).write_bytes(b"{}")
    made, page = build()
    assert not made.passed and "CHECKS FAILED" in page.text
    assert "Exhibits" not in page.headings
    for hidden in ("Black phone", "S-1001", "NEEDS EXPLANATION", "Store desk"):
        assert hidden not in page.text
    assert "any exhibits" in page.text  # it says that they were left out


def test_a_failed_evidence_check_withholds_the_exhibits_too(
        app_db, log, demo, tmp_path, unprinted):  # noqa: F811
    from caselens.generate import generate_case
    generate_case(tmp_path / "case", seed=1)
    import_case(app_db, log, tmp_path / "case", "analyst")
    made = report.build_report(app_db, log, tmp_path / "case", "analyst")
    assert made.passed and "Black phone" in Page(made.data).text
    (tmp_path / "case" / "travel_times.csv").write_bytes(b"x")
    made = report.build_report(app_db, log, tmp_path / "case", "analyst")
    assert not made.passed and "Black phone" not in Page(made.data).text


def test_typed_text_stays_text(build, app_db, log, tmp_path):  # noqa: F811
    made_book = exhibits.Exhibits(log)
    register(made_book, app_db, log, tmp_path)
    add(made_book, app_db, log, tmp_path, description="<script>x</script> & <b>bold</b>")
    _, page = build()
    assert "<script>x</script> & <b>bold</b>" in page.text
    assert "script" not in page.tags and "b" not in page.tags


def test_the_tables_fit_the_page_and_every_time_names_its_zone(build, demo):
    made, page = build()
    for group in re.findall(r"<colgroup>(.*?)</colgroup>", made.data.decode("utf-8")):
        assert sum(map(int, re.findall(r'width="(\d+)%"', group))) == 100
    timed = [w for w in page.words if re.search(r"\d\d:\d\d", w)]
    assert timed and all("UTC" in w or "Asia/Kolkata" in w for w in timed)


def test_an_own_experiment_report_never_says_simulated(
        app_db, log, tmp_path, unprinted):  # noqa: F811
    write_own_case(tmp_path / "own")
    import_case(app_db, log, tmp_path / "own", "analyst")
    page = Page(report.build_report(app_db, log, tmp_path / "own", "analyst").data)
    assert "No exhibits were added to this case." in page.text
    assert "simulated" not in page.text.lower()


def test_the_real_pdf_has_the_label_on_every_page_and_all_of_the_exhibits(
        app_db, log, demo, tmp_path):  # noqa: F811
    made = report.build_report(app_db, log, tmp_path, "analyst")
    pages = [p["text"] for p in read_pages(made.data)]
    assert all("SIMULATED DATA" in text for text in pages)
    whole = re.sub(r"\s", "", "".join(pages))
    for exhibit in demo:
        assert re.sub(r"\s", "", exhibit.description) in whole
        for flag in check(exhibit):
            assert re.sub(r"\s", "", flag.text) in whole


def test_the_report_says_that_it_does_not_show_the_lab_record_yet(build, demo):
    _, page = build()
    assert "Lab record" in page.text and "15 entries" in page.text
    assert "does not show notes or results yet, released or not" in " ".join(page.text.split())
    assert "Which files were deleted" not in page.text
    assert "Example text for the demo" not in page.text
