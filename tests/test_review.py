"""The checked view of an imported case: what the command and the screen show."""

import dataclasses
import json
from collections import Counter

import pytest

from caselens import review
from caselens.custody import CustodyLog
from caselens.db import connect
from caselens.generate import generate_case
from caselens.importer import import_case


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


@pytest.fixture
def log(settings, case_id, tmp_path):
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


@pytest.fixture
def imported(app_db, log, folder):
    import_case(app_db, log, folder, "analyst")
    return folder


def withheld(result, word):
    assert any(word in p for p in result.problems), result.problems
    assert result.findings == []


def test_an_untouched_case_shows_findings_that_match_the_key(app_db, log, imported):
    result = review.load_review(app_db, log, imported)
    key = json.loads((imported / "answer_key.json").read_text(encoding="utf-8"))
    assert result.problems == [] and result.notices == []
    assert Counter(f.label for f in result.findings) == Counter(
        s["expected"] for s in key["scenarios"])
    assert len(result.events) == 34
    assert [status for _, _, status in result.files] == ["matches"] * 7
    assert {e.time_kind for e in result.events} == {"within", "throughout"}
    assert result.offsets and result.custody


def test_a_changed_file_withholds_the_findings(app_db, log, imported):
    path = imported / "travel_times.csv"
    path.write_bytes(path.read_bytes().replace(b"600", b"001"))
    result = review.load_review(app_db, log, imported)
    withheld(result, "travel_times.csv has changed")
    assert ("travel_times.csv" in [name for name, _, status in result.files
                                   if status != "matches"])


def test_a_damaged_custody_log_withholds_the_findings(
        app_db, log, imported, tamper_db, case_id):
    with tamper_db.cursor() as cursor:
        cursor.execute("UPDATE custody_log SET actor = 'x' WHERE `sequence` = 1"
                       " AND case_id = %s", (case_id,))
    result = review.load_review(app_db, log, imported)
    withheld(result, "does not match its hash")
    assert result.custody  # still shown


def test_an_event_added_to_the_database_withholds_the_findings(app_db, log, imported, case_id):
    """The app user may INSERT, so stored events are compared with the files."""
    with app_db.cursor() as cursor:
        cursor.execute(
            "INSERT INTO `event` (case_id, source_file, source_line, module, description,"
            " subject, location, time_kind) VALUES (%s, 'gate_access.csv', 999, 'm', 'd',"
            " 'P1', 'Hostel', 'within')", (case_id,))
    withheld(review.load_review(app_db, log, imported), "do not match the evidence files")


def test_events_stored_before_time_kinds_are_gaps_not_guesses(
        app_db, log, imported, case_id, monkeypatch):
    real = review.stored_events
    monkeypatch.setattr(review, "stored_events", lambda conn, case: [
        dataclasses.replace(e, time_kind=None) for e in real(conn, case)])
    result = review.load_review(app_db, log, imported)
    assert result.problems == []
    assert any("before time kinds" in n for n in result.notices)
    assert {f.label for f in result.findings} == {"GAP"}


def test_a_case_that_was_never_imported_says_so(app_db, log, folder):
    withheld(review.load_review(app_db, log, folder), "nothing has been imported")


def test_the_command_prints_findings_with_both_sources(
        settings, app_db, log, imported, case_id, capsys):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    args = [str(imported), "--case-id", case_id]
    assert review.main(args, on_test_db, log.anchor_path.parent) == 0
    output = capsys.readouterr().out
    assert "SIMULATED DATA" in output and "HARD  subject P1" in output
    assert "gate_access.csv line" in output and "cctv_log.csv line" in output
    assert "NONE  subject" not in output
    assert review.main(args + ["--all"], on_test_db, log.anchor_path.parent) == 0
    assert "NONE  subject" in capsys.readouterr().out
