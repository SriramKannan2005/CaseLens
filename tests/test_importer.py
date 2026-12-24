"""Importing a case into the database: all of it or none of it."""

import dataclasses
import hashlib

import mysql.connector
import pytest

from caselens import importer
from caselens.custody import CustodyLog, TamperError
from caselens.db import connect
from caselens.generate import generate_case


@pytest.fixture
def folder(tmp_path):
    generate_case(tmp_path / "case", seed=1)
    return tmp_path / "case"


@pytest.fixture
def log(settings, case_id, tmp_path):
    """The custody log has its own connection, apart from the events."""
    conn = connect(settings, settings.test_database)
    yield CustodyLog(conn, case_id, tmp_path / "anchors")
    conn.close()


def stored(conn, case_id):
    with conn.cursor() as cursor:
        cursor.execute("SELECT source_file, source_line, start_time, end_time FROM `event`"
                       " WHERE case_id = %s", (case_id,))
        return cursor.fetchall()


def actions(log):
    return [e.action for e in log.entries()]


def break_two_rows(folder):
    for name in ("gate_access.csv", "cctv_log.csv"):
        path = folder / name
        lines = path.read_text(encoding="utf-8").splitlines()
        lines[1] = "not a time,P1,Library,x,"
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def repair(folder, originals):
    for name, data in originals.items():
        (folder / name).write_bytes(data)


def test_events_are_stored_and_every_file_is_recorded_first(app_db, log, case_id, folder):
    result = importer.import_case(app_db, log, folder, "analyst")
    rows = stored(app_db, case_id)
    assert len(rows) == result.events == 34
    assert sum(1 for r in rows if r[2] is None) == result.unknown_times == 1
    entries = log.entries()
    assert [e.file_path for e in entries if e.action == "INGEST"] == [
        "case.json", "travel_times.csv", "gate_access.csv", "cctv_log.csv",
        "phone_log.csv", "statements.txt", "camera.avi"]
    assert entries[-1].action == "IMPORT_COMPLETE"


def test_one_bad_row_anywhere_means_no_events_and_every_bad_row_listed(
        app_db, log, case_id, folder):
    break_two_rows(folder)
    with pytest.raises(importer.CaseError) as error:
        importer.import_case(app_db, log, folder, "analyst")
    assert [(p.file, p.line) for p in error.value.problems] == [
        ("gate_access.csv", 2), ("cctv_log.csv", 2)]
    assert stored(app_db, case_id) == []
    assert [(e.action, e.file_path) for e in log.entries()] == [
        ("IMPORT_FAILED", "gate_access.csv"), ("IMPORT_FAILED", "cctv_log.csv")]


def test_a_corrected_case_imports_after_a_failed_attempt(app_db, log, case_id, folder):
    originals = {n: (folder / n).read_bytes() for n in ("gate_access.csv", "cctv_log.csv")}
    break_two_rows(folder)
    with pytest.raises(importer.CaseError):
        importer.import_case(app_db, log, folder, "analyst")
    repair(folder, originals)
    assert importer.import_case(app_db, log, folder, "analyst").events == 34


def test_if_the_database_rejects_an_event_nothing_is_kept(
        app_db, log, case_id, folder, monkeypatch):
    real = importer.to_events

    def one_too_long(case, offsets):
        events = real(case, offsets)
        events[-1] = dataclasses.replace(events[-1], subject="x" * 200)
        return events

    monkeypatch.setattr(importer, "to_events", one_too_long)
    with pytest.raises(mysql.connector.Error):
        importer.import_case(app_db, log, folder, "analyst")
    assert stored(app_db, case_id) == []
    assert actions(log) == ["IMPORT_FAILED"]

    monkeypatch.setattr(importer, "to_events", real)
    assert importer.import_case(app_db, log, folder, "analyst").events == 34


def test_if_recording_a_file_fails_no_events_are_kept(
        app_db, log, case_id, folder, monkeypatch):
    def fail(*args, **kwargs):
        raise OSError("disk full")

    monkeypatch.setattr(importer, "register_file", fail)
    with pytest.raises(OSError):
        importer.import_case(app_db, log, folder, "analyst")
    assert stored(app_db, case_id) == []


def test_importing_the_same_case_twice_is_refused(app_db, log, case_id, folder):
    importer.import_case(app_db, log, folder, "analyst")
    with pytest.raises(importer.AlreadyImported):
        importer.import_case(app_db, log, folder, "analyst")
    assert len(stored(app_db, case_id)) == 34


def test_a_file_changed_after_it_was_recorded_stops_the_import(app_db, log, case_id, folder):
    from caselens.evidence import register_file
    register_file(log, folder, "statements.txt", "analyst")
    (folder / "statements.txt").write_bytes(b"# SIMULATED\n")
    with pytest.raises(TamperError):
        importer.import_case(app_db, log, folder, "analyst")
    assert stored(app_db, case_id) == []


def test_a_changed_file_found_during_import_is_written_to_the_custody_log(
        app_db, log, case_id, folder):
    from caselens.evidence import register_file
    register_file(log, folder, "statements.txt", "analyst")
    (folder / "statements.txt").write_bytes(b"# SIMULATED\n")
    with pytest.raises(TamperError, match="has changed"):
        importer.import_case(app_db, log, folder, "analyst")
    last = log.entries()[-1]
    assert (last.action, last.file_path) == ("TAMPER_DETECTED", "statements.txt")
    assert last.file_hash == hashlib.sha256(b"# SIMULATED\n").hexdigest()


def test_a_damaged_custody_log_reports_the_original_problem(
        app_db, log, tamper_db, case_id, folder, monkeypatch):
    def damage():
        with tamper_db.cursor() as cursor:
            cursor.execute("UPDATE custody_log SET actor = 'x' WHERE case_id = %s", (case_id,))

    log.append("analyst", "NOTE")
    while_importing(monkeypatch, damage)
    with pytest.raises(TamperError, match="entry 1 does not match its hash"):
        importer.import_case(app_db, log, folder, "analyst")
    assert stored(app_db, case_id) == []


def while_importing(monkeypatch, action):
    """Run action after the files are checked and before anything is stored."""
    real = importer.to_events

    def interrupted(case, offsets):
        monkeypatch.setattr(importer, "to_events", real)
        action()
        return real(case, offsets)

    monkeypatch.setattr(importer, "to_events", interrupted)


def test_a_file_recorded_with_other_contents_during_the_import_stops_it(
        app_db, log, case_id, folder, monkeypatch):
    from caselens.evidence import register_file
    while_importing(monkeypatch, lambda: register_file(
        log, folder, "statements.txt", "someone", data=b"other contents"))
    with pytest.raises(TamperError):
        importer.import_case(app_db, log, folder, "analyst")
    assert stored(app_db, case_id) == []


def test_two_imports_of_one_case_cannot_run_at_the_same_time(
        app_db, log, settings, case_id, folder, tmp_path, monkeypatch):
    others = [connect(settings, settings.test_database) for _ in range(2)]
    second_log = CustodyLog(others[1], case_id, tmp_path / "anchors")
    refused = []

    def second_import():
        try:
            importer.import_case(others[0], second_log, folder, "analyst")
        except importer.ImportInProgress:
            refused.append(True)

    while_importing(monkeypatch, second_import)
    try:
        assert importer.import_case(app_db, log, folder, "analyst").events == 34
    finally:
        for conn in others:
            conn.close()
    assert refused == [True]
    assert len(stored(app_db, case_id)) == 34


def test_events_and_custody_log_must_not_share_a_connection(app_db, case_id, folder, tmp_path):
    with pytest.raises(ValueError):
        importer.import_case(app_db, CustodyLog(app_db, case_id, tmp_path), folder, "analyst")


def test_the_report_shows_how_each_range_was_worked_out(app_db, log, folder):
    result = importer.import_case(app_db, log, folder, "analyst")
    report = importer.format_report(result)
    cctv = next(o for o in result.offsets if o.source == "cctv_log.csv")
    assert "SIMULATED" in report
    assert f"{cctv.low:+d} s to {cctv.high:+d} s" in report
    for shared in cctv.shared:
        assert f"{shared.ref}  line {shared.source_line}" in report
        assert f"{shared.difference:+d} s" in report


def test_command_line_imports_and_lists_problems(settings, case_id, folder, tmp_path, capsys):
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    args = [str(folder), "--case-id", case_id]
    original = (folder / "gate_access.csv").read_bytes()
    (folder / "gate_access.csv").write_bytes(b"wrong\n")
    assert importer.main(args, on_test_db, tmp_path / "anchors") == 1
    assert "gate_access.csv line 1" in capsys.readouterr().out
    (folder / "gate_access.csv").write_bytes(original)
    assert importer.main(args, on_test_db, tmp_path / "anchors") == 0
    assert "34 events" in capsys.readouterr().out


def test_command_line_errors_are_escaped(settings, case_id, folder, tmp_path, capsys,
                                         monkeypatch):
    def fail(*args):
        raise ValueError("bad" + chr(27) + "[2J")

    monkeypatch.setattr(importer, "import_case", fail)
    on_test_db = dataclasses.replace(settings, database=settings.test_database)
    assert importer.main([str(folder), "--case-id", case_id], on_test_db, tmp_path) == 1
    assert chr(27) not in capsys.readouterr().out
